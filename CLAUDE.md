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
  "max_attempts": 6,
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
- **Anything else** (most of the workload — 83 of the 94 QUEST structures)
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
  of those — `metal_center` is the literal string `none` on 739 of the rows,
  so the query matches all of them and discriminates nothing. Analogy for
  organics runs on chromophore (carbonyl n→π\*, conjugated π, amide), which
  `literature.csv` has no column for. The rows you cite here become the
  comparison set instead, so the result is checked against the reasoning that
  chose the space. It takes precedence over the metal query even when a metal
  IS present, which is deliberate: a generic same-metal match compares against
  every row for that element (131 flags for a single Fe run) and is mostly
  noise. Keep the prose explanation too — `grounded_in` records *which* rows,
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
  trusting the frontier.** `active_space_orbital_description` is filled on 2481
  of the 2974 rows and is already written in AVAS's own terms — "24 porphyrin pi
  orbitals + Fe 3d, 4s, 4p, 4d complete shells + 4 N sigma lone pairs", "all Cu
  3d,4d + O 2p,3p". Taking only `nel`/`norb` off such a row and letting ORCA fill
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
     policy*. Found on acetaldehyde attempt 3, which converged in 125 cycles
     and ran NEVPT2 to completion while parsing as failed — the ladder then
     proposed escalating orbstep again (to NR) rather than reading the result.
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
default.** Measured on one sweep:

- **TRAH will not stop when it is already converged.** It imposes its *own*
  gradient-norm threshold of **1.00e-05** (printed in its `TRAH setting`
  block), 25x tighter than CASSCF's 2.50e-04. A block that plateaus between
  the two iterates toward its 500-macro ceiling on converged orbitals and
  never reaches NEVPT2. This hit **11 of 80** blocks in one arm, each burning
  a full 8h wall and producing no excitation energies. Manual 3.13.3.2
  documents **no settable CASSCF-TRAH tolerance** ("no need to play with any
  input parameters"), so do not invent a keyword for it.
- **SuperCI_PT (the default) converges too slowly on hard cases** and
  exhausts `casscf_maxiter` — 14 blocks in the same sweep reached
  `MACRO-ITERATION 500` with dE still ~1.9e-06, above `etol 1e-7`, and ORCA
  aborted with "This wavefunction IS NOT FULLY CONVERGED".

→ **TRAH to converge, SuperCI_PT to finish.** If the diagnosis is *not
  converged* (large gradient), escalate to `orbstep TRAH`. If the diagnosis is
  *converged but not stopping* (gradient below 2.5e-04 under TRAH), drop
  `orbstep` and restart from **TRAH's own orbitals** — not the original guess —
  under the default SuperCI_PT. That recovered 11/11 blocks in 22 min to 2 h
  against an 8h timeout, a median ~13x speedup, changing nothing else.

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
lines anywhere. So `%scf rotate` acts on the *guess*, not on a converged set,
and without `MOREAD` from a `.gbw` you have actually inspected, the indices
`i` and `j` refer to orbitals nobody has looked at. Measured: the same rotation
pairs applied with `MOREAD` moved the intended orbitals, and applied to a fresh
guess moved different ones and landed in a different, worse solution. This is
why "only from a converged `.gbw`" above is a hard requirement rather than
good practice.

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
rotation is the wrong tool; use AVAS (below), which is incompatible with
symmetry and so must be run without it.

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

**Check the space survived the optimisation, not just that it was built.** An
SVD of the orbital overlaps after CASSCF answers a different question from
whether AVAS chose well: singular values close to 1.0 mean the active space is
essentially the one AVAS handed over, and values well below mean the optimiser
moved somewhere else.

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
A heteroatom in a conjugated ring does not automatically contribute one: in
five-membered aromatics (furan, pyrrole, thiophene) the heteroatom's in-plane
lone pair sits in the sigma framework and is *not* part of the chromophore, and
targeting the pi system alone reproduces the published space and its excitation
energies to ~0.05 eV. In azines the ring-nitrogen lone pairs carry the n->pi\*
states and leaving them out is not a small error — the states cannot be
described at all, and every computed energy comes out systematically high
(measured: +0.9 eV on a one-nitrogen ring, +1.6 eV on a two-nitrogen one).
Decide from the states you are after: if any of them is n->pi\*, the n orbital
must be in the space.

**When it does belong, target ONE in-plane p per heteroatom — and the direction
depends on the heteroatom's COORDINATION, which is where this is easy to get
wrong.** A heteroatom has two in-plane lone-pair-like orbitals and only one of
them carries n->pi\*:

- **Two or more bonded neighbours** (a ring nitrogen): the n orbital points
  along the in-plane bisector *away* from those neighbours.
- **Exactly one bonded neighbour** (a carbonyl O, a thione S): the n orbital is
  **perpendicular to the bond**, in the molecular plane. The along-axis orbital
  is the sigma-type lone pair and does *not* participate in n->pi\*. Do not
  reach for a bisector here — with one neighbour it degenerates to the bond axis
  and picks the wrong orbital of the two.

Both branches are measured, and the difference between them is large. Using
the bisector everywhere fixed two-coordinate ring nitrogens almost exactly
(+0.906 -> +0.057, +1.630 -> +0.059) and left one-coordinate carbonyls and
thiones untouched (+3.47 -> +3.57, +2.30 -> +2.29) — same code, opposite
outcomes, split purely by coordination. Switching those to the perpendicular
direction moved the whole class from **signed median +2.190 to +0.055 eV over
48 states across 10 molecules** (MedAE 2.249 -> 0.093), with six molecules
inside 0.08 eV and glyoxal, thioacetone and thiopropynal reproducing the
reference to under 0.01. Getting this one direction wrong costs 2-4 eV on every
carbonyl and thione, which is larger than any other single choice in this rule.

**A negative error is a different failure and must not be averaged in with
these.** Under-correlating a space raises excitation energies, so the errors
above are all positive; one molecule in the same set ran negative throughout
(-1.78 with pi only, -3.06 with the lone pair added) and got *worse* as the
space improved. Whatever is wrong there is not the lone-pair direction, and
folding it into a class average hides both effects. Chase it separately.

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

Three things travel with it, all from the manual or measured:

- **"AVAS overwrites the number of active orbitals and electrons in the
  `%casscf` block!"** `nel`/`norb` become *outputs*. That is useful — a space
  AVAS derives independently is a genuine check on a cited one — but any
  reasoning that assumes the requested values survived is wrong.
- The selection threshold (singular value > 0.4 by default) decides what is
  taken; a different threshold is a different space.
- **AVAS cannot be combined with symmetry.** ORCA refuses outright: *"AVAS
  cannot be used with point-group symmetry at the moment. Sorry!"* Chaining
  does not rescue it either — AVAS orbitals fed into a later `UseSym` run were
  discarded and the space re-derived from the frontier. So AVAS and the
  symmetry section below are alternatives, never a combination.

**`ActConstraints` (manual 3.13) guards a *different* failure: an orbital
rotated OUT of the active space during optimisation.** Set to `1` it maximises
overlap with the active orbitals it started from and, if the composition
changes anyway, ORCA aborts and keeps the last valid set rather than quietly
optimising into some other space. Worth knowing when a carefully chosen space
drifts. It does **not** validate a starting rotation — it constrains what
happens after one — so it is no protection against the irrep error above.
Note the default is `2` (natural orbitals) under SuperCI, so setting it
changes the optimiser's behaviour and not merely its bookkeeping.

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

**Compare like with like: CASSCF against CASSCF, never against NEVPT2.**
This paragraph previously cited cyclopentadienethione's energy "swinging
between -590.16 and -589.23 Ha across its attempts" as an example of
state-switching. That was wrong, and the error is instructive enough to
record rather than silently delete. Re-running the molecule (2026-08-11)
and extracting *both* levels of theory from each attempt gives:

| attempt | CASSCF | NEVPT2 |
| --- | --- | --- |
| 3 (fresh guess at full size) | -589.2313 | -590.1591 |
| 5 (buildup, `MOREAD`) | -589.2953 | -590.1729 |
| 6 (+1 root) | -589.2953 | -590.1733 |

Both quoted numbers are reproduced by a *single* attempt — -590.16 is its
NEVPT2 total energy and -589.23 its CASSCF one. The 0.93 Ha "swing" is just
the NEVPT2 dynamic-correlation correction for a C5H4S molecule, not two
electronic states 23.7 eV apart. `parse_orca_output` returns
`state_energies` (CASSCF) and `nevpt2_state_energies` separately for exactly
this reason; mixing them manufactures a pathology out of arithmetic.

A **real** state-switch on this molecule was found in the same re-run, and
it is an order of magnitude smaller: attempt 3's CASSCF minimum sat 64 mEh
*above* attempt 5's at identical (12,13). What proved it was not any
historical figure but an internal contradiction — a CAS(6,6) π-only core
converged to -589.2606, i.e. **below** attempt 3's larger (12,13) space,
which is variationally impossible when the larger space contains the
smaller. That contradiction is the reliable test; a remembered number is not.

The fix was a two-stage buildup rather than another fresh guess: converge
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
happened to mix in and correlate. This was found, not hypothesized: a
post-hoc audit of the formaldehyde-family carbonyl active spaces (CAS(6,5),
grounded in `W2099962686-f`) turned up a converged, clean-looking orbital at
NOON 0.33 — comfortably mid-window — whose Löwdin composition was 68%
combined H-1s character, in a space the citation describes as entirely
C–O-centered (σ/σ*, π/π*, one O lone pair). No occupation-based check in
this ladder could ever have caught that; only reading what atom the orbital
is actually built from does.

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
| benzene π over six carbons | atom decided by 0.4% noise | **99%** declared → clean |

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

**The floor is 30%, not 50%, because of sp hybridization.** A Löwdin
decomposition splits an sp hybrid ~50/50 s:p, so at a 50% floor every σ
bonding orbital in a linear sp system sits *exactly on* the threshold and a
few points of ordinary numerical scatter decides whether it gets flagged —
a coin-flip false positive on a perfectly legitimate orbital, and this sweep
is full of sp systems (diacetylene, cyanoacetylene, ethynyl, cyanogen,
carbon_trimer, CN, CO⁺, NCO…). The separation actually needed is between an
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

**Bonding cannot use one global distance.** Measured on this sweep's own
geometries, a 1.9 Å cutoff failed to recognise the *only* bond in `cucl`
(Cu–Cl 2.07 Å) and `zns` (Zn–S 2.07 Å) — both diatomics — so their core
would collapse to a single atom and the partner's orbitals would read as
remote. `alch2` (Al–C 1.96 Å) failed the same way. Radii scale with the
elements involved, so the test has to as well; it still correctly refuses
benzene's para carbons at 2.79 Å. An orbital drawing under half its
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
(the current state of all 94 sidecars) that second pass simply finds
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

The band test this rule used to describe — orbitals at roughly 0.02–0.05 or
1.95–1.98 *just outside* the `norb` window — was **removed as anti-correlated
with the truth** (commit `b1d9ce3`). An edge orbital at 1.97 is barely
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
healthy space by construction — measured on a real converged CAS space
(cno), 8 of 10 orbitals fall inside these bounds and 9 of 10 are genuinely
multireference. Testing each orbital individually would expand every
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
(≥1.991) every time it fired — alch2, butadiene, formamide, acrolein — each
costing an attempt and a manual revert. The virtual side is sound: virtuals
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
practical root count. Seen on beryllium (the sweep's only single-atom
system): gaps of 0.000 and 0.002 eV, six expansions, budget exhausted with
every attempt converging cleanly. Not a misfire — each check was locally
correct — but the heuristic's assumption that a stopping point exists above
the states you want does not hold there.
**Under symmetry this check changes meaning.** With `! UseSym` the roots in a
block are the lowest of that multiplicity *and that irrep*, so the gap at the
top of the window is a gap within one irrep. A small gap there says nothing
about states of other irreps, and a large one does not mean the window is
complete — the next state overall may sit in a different block entirely. Judge
the window per irrep, and reach other irreps by adding blocks rather than by
widening this one.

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
is the configuration.** `literature.csv` is unanimous here. Of 93 entries whose
point group has degenerate irreps, **none selects states by irrep**; the ones
that state a convention take the *complete* set generated by the open shell,
equally weighted:

- "all states generated by redistributing the d electrons among the
  metal-centred orbitals, equally weighted" (D4h Mn/Fe/Co/Ni entries)
- "21 sextet, 224 quartet and 490 doublet spin states — the complete f9
  manifold" (Dy entries, 744 roots)

So for these systems do not ask "how many roots"; ask what the configuration
generates and take all of it. d^n in five metal d orbitals, f^n in seven f
orbitals: the multiplicity-resolved counts follow combinatorially and are what
the citation should be quoting. A partial manifold is the error to avoid, and
the size of the complete one is not negotiable — 744 roots for f9 is correct,
not excess.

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

**Bound the state-average, and SPLIT rather than widen past the bound.** This
sub-check has no upper bound as written, and following it mechanically drives
molecules to 13-18 roots. A wide state-average is not free: the orbitals become
a compromise across every state in it. Measured on this sweep over 58 paired
states, the narrower of two windows was closer to the reference on 60% of them
(MedAE 0.215 vs 0.278 eV).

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
f-block, whose tail runs much further — one dysprosium entry is state-averaged
over "21 sextets, 224 quadruplets and 300 of 490 doublets". A metal wants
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

Rules A–F are structurally incapable of producing a Rydberg state. This was
measured, not suspected: on a 2026-08 validation sweep, roughly a quarter of
the reference states were Rydberg and **the sweep computed none of them.** The cause is
not that they are hard — it is that they are one orbital outside the window
and invisible to every test here. Taking each molecule's converged active
window `lo–hi` and asking where its lowest diffuse orbital sits, the answer
was **exactly `hi+1` on all 22 molecules checked**. The valence space
terminates precisely where the Rydberg manifold begins.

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
from a valence 2s there — which is what blocked this route until MCRPA
(manual 5.8) was tried. MCRPA is CASSCF linear response; the *orbital* part of
its excitation vector spans the inactive→virtual and active→virtual blocks, so
it reaches Rydberg states through the virtual space and names the acceptor MO
of each one directly (`A 5 ( 18) -> V 0 ( 19)`). Run it from the converged
`.gbw` with `nroots 1` in `%casscf` and a generous `%mcrpa NRoots`; states
whose CI weight is ≈ 0 and whose amplitude is carried by an A/I→V pair are the
Rydberg ones, in energy order.

Because none of that consults `test/questdb/`, **rule G is legal in a blind
run.** Whether a molecule has low-lying Rydberg states is an *output* of the
probe, never an input. (Which states to compute is in any case a control, not
an answer — see "Answers versus controls".)

**Use MCRPA to identify, never to answer.** Its own excitation energies run
systematically **~+0.5 eV high** (measured: acetone +0.56 over four states,
butadiene +0.51 over four) because it is CASSCF linear response with no
dynamic correlation. Reporting those beside SC-NEVPT2 valence numbers mixes
levels of theory. Put the identified orbitals into the active space and run
ordinary SA-CASSCF + NEVPT2 instead; acetone's n→3s then lands at 6.653 eV
against a 6.644 reference.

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
file lists exponents explicitly, so this needs no guessing. Measured, it
separates cleanly:

| molecule | state | diffuse weight | character |
| --- | --- | --- | --- |
| formaldehyde | 1 (4.27 eV) | **0.034** | n→pi\* valence |
| formaldehyde | 3, 4, 7 | 0.84–0.97 | Rydberg |
| acetone | 1 (4.81 eV) | **0.075** | n→pi\* valence |
| acetone | 3, 9, 13 | 0.97–0.996 | Rydberg |

**Do not score diffuseness by basis-function INDEX instead.** Weighting the
highest-index contracted function per shell looks equivalent and is not: in an
augmented basis the virtual space is largely *spanned* by diffuse functions, so
index-weight over-reports badly — it flagged acetone's LUMO and 59 of 322 MOs
as diffuse. The exponent is the physical quantity; the index is a bookkeeping
artefact.

Treat the result as a spectrum, not a label. Butadiene's lowest state lands at
0.672 — genuinely intermediate, because its 1Bu carries real valence/Rydberg
mixing — so a threshold will mislabel mixed states no matter where it is put.

→ **The action**: extend `norb` to swallow the identified acceptors (they are
  usually contiguous just above the window), or `rotate` a specific MO in when
  one lies high in the virtual manifold; raise `nroots` to reach the highest
  Rydberg state in MCRPA's own ordering; restart from the converged `.gbw`.
  Three thresholds, all calibrated on this sweep:

  | quantity | value | evidence |
  | --- | --- | --- |
  | orbitals added | **≥ 5** | +1 populated 0/8 blocks; +2 1/3; +3 5/9; +4 5/6; **+5 10/10**; +6 5/7 |
  | CI dimension | **≤ 500 k** | `alch2` at CAS(9,16) = 7.9 M failed at every `%maxcore` |
  | extra roots, non-ground block | **+3** | MCRPA orders singlets only; a triplet manifold is denser, and `acetaldehyde` m3 returned 0 Rydberg states at the singlet count |

  **Count only blocks that have Rydberg states to find.** A first pass at this
  threshold scored every finished run, and a block whose molecule simply has no
  low-lying Rydberg states reports zero — correctly — and looked identical to a
  failure. That contaminated denominator made +4 look like a coin flip (9/18)
  and prompted a re-run of the "failures" at +6, all five of which were blocks
  with no Rydberg references at all. Restricted to blocks that do have them the
  trend is monotonic and +5 is perfect, which is where the threshold sits.
  Distinguishing "found nothing" from "there was nothing to find" is the whole
  content of this calibration.

  When the CI cap and the orbital count conflict, the cap wins and the molecule
  is recorded as reduced coverage — a declared resource limit, not a chemistry
  judgement.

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
MCRPA identification, multi-acceptor unions, a minimum orbital count, a CI cap
-- exists because it tries to make ONE wide active space serve valence and
Rydberg states together. A dedicated calculation need not: a space one orbital
larger than the valence one, averaged over a couple of roots, can carry the
lowest Rydberg states on its own. If the molecule's states are being
run as separate calculations (see rule E's split), the Rydberg action collapses
to "add the diffuse orbital, average over 2-3 roots" and most of this rule is
unnecessary. The identification step is still needed regardless -- a published
space may simply name the diffuse orbital, whereas an agent deriving its own
space has to find it -- but the action it feeds should be the smallest space
that holds the target states, not the largest the CI cap allows.

**Verify by character before believing any of it.** A run has only produced a
Rydberg state if some state's dominant CI configuration actually occupies one
of the added orbitals. Checking this caught 13 of 25 runs in one arm that had
converged cleanly and produced nothing — every one of them a molecule where
too few orbitals had been added. A run that fails this gate is
`NOT_COMPUTED`, never a state matched by energy order.

**H. None of the above — converged, orbitals sensible, occupations clean,
literature-consistent**
→ `status = converged`. Done.

**Give up conditions** (set `status = needs_review`, stop looping):
- `attempt >= max_attempts` (default **8**, raised from 6: several molecules
  legitimately needed 4–5 consecutive rule-E expansions and exhausted the
  old budget on ordinary progress, and the widened root-gap check above now
  competes for the same attempts)
- Energy is diverging or oscillating between attempts rather than improving
  — compared **only across attempts with an unchanged setup**: same `nel`,
  same `norb`, *and* same `nroots`. A resize restarts from a fresh guess and
  a larger space is essentially always lower by the variational principle
  regardless of solution quality; widening `nroots` changes what the
  orbitals compromise across, so the ground state's own energy can drift
  upward benignly. Comparing across either kind of change misread healthy
  rule-E sequences as divergence and permanently killed molecules
  mid-progress — 13 in one sweep on the size axis, then beryllium on the
  `nroots` axis. Only attempts that actually converged count; a
  non-converged CASSCF's energies can be a partial read from an iteration
  that never settled.
- A computed relative state energy exceeds
  `config.MAX_PLAUSIBLE_EXCITATION_EV` (30 eV) at either CASSCF or NEVPT2
  level — a corrupted result (e.g. an intruder-state PT2 breakdown), not a
  real excitation energy. Found via cyclobutadiene reporting up to 576 eV,
  which previously needed a human to notice; before it was excluded it
  single-handedly drove NEVPT2 RMSE from 1.4 to 14.9 in the benchmark.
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

This is not hypothetical — 15 rows mined from two QUEST papers were removed
on 2026-08-03 for exactly this reason, covering 14 held-out molecules
(benzene, pyrazine, glyoxal, tetrazine, …) complete with their TBE values.

So: if a QUEST number would have changed a decision, cite an **independent**
primary source for that fact — a paper that is not part of the QUEST series
— and add *that* to `literature.csv`. If the only source is QUEST itself,
the honest outcome is `needs_review`, not a re-import under a different
citation. A molecule being *named* in both files is fine and expected
(benzene has been studied independently many times); what must never be
shared is a QUEST paper as the source.

### Answers versus controls

Not everything read from the benchmark is a leak, and the line is worth
stating because it was previously being drawn by instinct.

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

For the current QUEST sweep the fixed control is **aug-cc-pVTZ, no
relativistic treatment** (the set contains only light main-group elements),
at the QUEST geometry. Active spaces continue to be grounded and cited
per-molecule as above — that is the thing being measured.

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

- `cyanoacetylene_2` asked for **4 roots** and was given a 2 h limit on that
  basis. Its CAS(14,13) is **2.9 M determinants**; it hit the wall at 2:00:23.
- `alch2` at CAS(9,16) is **7.9 M** and died on "Not enough memory for NEVPT2"
  at `%maxcore` 3000 **and again at 7000** — no memory setting rescues a space
  that size, and the template's `%maxcore` had been inherited unchanged from a
  3-root valence job.
- Trimming a space is dramatic in the right direction: `tetrazine` CAS(14,14)
  → CAS(14,11) is 11.8 M → 108 k, and `alch2` CAS(9,16) → CAS(9,12) is 7.9 M
  → 392 k.

So: compute `dim` before submitting, tier walltime and `%maxcore` on it, and
refuse to submit above a cap rather than discovering it as a rule-A timeout on
every large molecule in turn. A threshold calibrated on small carbonyls does
not transfer to CAS(14,14) — `MIN_ADDED` from rule G is exactly such a rule,
and the cap has to win when they conflict.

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
specifies its states by irrep — QUEST records `state_average_irreps` such as
`(1,0,0,2)`, meaning one root in a1 and two in a2 — cannot be matched that
way, and the mismatch surfaces later as a scoring problem that no amount of
clever pairing fixes. Requesting the same NUMBER of states is not requesting
the same states.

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

Worked on acetaldehyde, whose published space is `(3,2)` over `a',a"`:
A' takes HOMO, LUMO, HOMO-1 = 2 occupied of 3; A" takes HOMO, LUMO = 1 of 2
(pi, pi*). nel = 2 x 3 = 6, so the space is CAS(6,5), the literature value.

**It is NOT "the n orbitals closest to the HOMO-LUMO midpoint by energy".**
That phrasing stood here previously and is wrong — it fails the very example
above. Virtual orbitals cluster tightly just above LUMO while occupied ones are
spread far below (acetaldehyde: virtuals at 0.026, 0.039, 0.042, 0.053 Eh
against occupieds at -0.428, -0.505, -0.563), so ranking by |E - midpoint|
systematically over-selects virtuals: A' returns 1 occupied of 3 and A"
returns **0** of 2, giving nel = 2 instead of 6. Energy distance is not the
right metric; position relative to each irrep's own frontier is.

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

`NormalPrint` truncates the orbital listing, and by more than "may not cover a
large one" — measured, **vinyl printed 46 MOs of a 161-function basis**. Worse,
the truncation window is *method-dependent*: UHF and ROHF on the same molecule
and basis reported different per-irrep MO counts, which is impossible for a
quantity symmetry and basis fix completely, so at most one could have been
right and in fact neither was. Use `! LargePrint` whenever the per-irrep
frontier structure matters; it prints the full space (vinyl: 161 = the basis
dimension, A':133 A":28) and the character table with irrep indices besides.

And an **open-shell SCF under `! UseSym` may not be reproducible at all.**
Inputs differing *only* by `NormalPrint` vs `LargePrint` — a pure
output-verbosity keyword that cannot change physics — gave total energies up to
**83.58 Eh apart** on 5 of 7 open-shell molecules, every one of them reporting
`SCF CONVERGED`. The symmetry-constrained solutions are not unique and the run
settles into different ones. Do not ground a decision on such a run without
reproducing it first, and prefer to report the molecule as underived.

**Do not infer a missing parameter by fitting it to reference energies.**
Scanning candidate `nel` values and keeping whichever best reproduced a
published CASSCF number looked like it worked -- median error fell from 1.03
to 0.26 eV -- and was overfitting: 30 of 43 molecules had only two or fewer
reference values constraining a choice among 5-8 candidates, and the winners
included CAS(2,8) for benzene, whose pi system holds six electrons. A
parameter derived from structure is worth more than one fitted to answers.

## Scoring a finished sweep against the benchmark

Nothing in this policy used to say how to *compare* results to
`test/questdb/`, and the omission was expensive: a first pass reported
**MedAE 0.708 eV** where character-aware matching on the same runs gives
**0.172 eV**. The difference was entirely in how states were paired.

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

The same artifact recurs *inside* a class when coverage is partial: a molecule
producing 2 Rydberg states against 6 references had them paired with the two
lowest, and scored +1.4 to +1.7 eV. Report per-molecule coverage alongside the
error so partial coverage is visible rather than absorbed.

**Parse NEVPT2 energies by the ROOT column, never by position.** NEVPT2
reorders states relative to CASSCF — formamide's NEVPT2 state 1 is CASSCF root
3. The transition table names the root explicitly; use it. Three consecutive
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

**Reference every block to the ground multiplicity.** A single-multiplicity
run reports transition energies against its own lowest root, so a triplet-only
job reports T→T gaps, not excitation energies. Combine blocks through absolute
energies, `dE(m,k) = E(m,k) − E(ground_mult, 0)`.

**Prefer narrower state-averaged windows.** Measured over 58 paired states,
the narrower of two windows was closer to the reference on **60%** of them
(MedAE 0.215 vs 0.278). Splitting the multiplicities costs nothing — ORCA
averages across blocks by default (`bweight`, manual 3.13) — though note that
separated blocks then need the absolute-energy referencing above, and their
orbitals are no longer balanced against each other.

**Do not state a verdict from a partial sample.** Every early reading in this
sweep was confidently wrong and later reversed: state-averaging dilution read
"null, 50%" at n=20, "0.078 eV, 64%" at n=44, and settled at 0.033 eV at n=54;
the minimum diffuse-orbital count looked settled at 4 on 8 runs and turned out
to be a coin flip on 18. Report partial results as partial, and let the
pre-stated stopping point decide, not the first sample that looks conclusive.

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
  was validated on orbital *counts* — 161 MOs matching the basis dimension, 15
  electrons matching the molecule — and passed, while its total energies were
  **positive** (+18.81 Eh for CN, a bound molecule): the SCF had collapsed and
  the counts could not see it, because counts are fixed by the basis and the
  formula, not by the solution. Check a **total energy** against something
  already known — a converged run for the same molecule, or simply the sign —
  before trusting any derived quantity. It is one line and it catches whole
  classes of silent failure, the same way "check the ground state comes out
  lowest" does when scoring.
- Never restart the attempt counter or re-run an already-`converged`
  molecule without being asked.
- **Never solve an enlarged active space from a fresh guess when converged
  orbitals for a smaller one exist.** Pre-loading a bigger space and starting
  cold made 9 of 18 molecules settle into a worse minimum — up to **+68 mEh
  above** the same space reached incrementally, which is variationally
  impossible unless the optimiser found a different solution. Reseeding from
  the converged `.gbw` and changing nothing else recovered a median **+25.2
  mEh** (formamide +57.8, diazomethane_1 +50.3), and three molecules then
  landed at or below the incremental result. `MOREAD` from the smaller space
  is the default; the cyclopentadienethione two-stage buildup documented under
  rule D is the general case, not a curiosity. The one honest exception is
  rule E's own orbital-count expansion, where continuing leaves the added
  orbital inert *by design* — and even there the reseeded variant is worth
  trying when the space is heterogeneous.
  Beware the diagnostic trap this creates: comparing ground-state energies
  across two runs is only variational if `nel`, `norb` **and** `nroots` match.
  A different state-average optimises different orbitals, so a higher energy
  under a wider window is not evidence of a worse minimum (criegee_intermediate
  looked 42.6 mEh worse and was simply averaged over different states).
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
