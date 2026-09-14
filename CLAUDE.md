# CASSCF Decision Agent — Policy

You are running an autonomous loop that takes molecule geometries, builds ORCA
CASSCF inputs, submits them to SLURM, reads the results, and decides what to
do next. Follow this policy exactly.

**Decision authority (granted by the user): Claude makes chemistry
decisions autonomously — no human sign-off required.** This covers initial
active-space/multiplicity/charge choices (writing the `molecules/<mol_id>.json`
sidecar), stage transitions in an active-space buildup protocol, orbital
rotation choices, and toggling NEVPT2/SOC during intermediate stages for
efficiency. Ground every decision in: (1) the `active_space_protocol` column
of `database/literature.csv` for analogous systems, (2) literature precedent
in that file, (3) the escalation ladder below for convergence problems.
Log every decision with reasoning to `runs/<mol_id>/verdict.md` and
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

The failure has a recognisable shape: a route that succeeds on some molecules
is generalised into a pipeline, and the molecules it does not suit come back
wrong — and the wrongness is read as "the pipeline needs fixing" rather than as
*those molecules are telling you they need a different treatment*. Every sweep
in this repo that was run as one method over many molecules failed this way,
each on a different subset. In each case the method was fine; applying it
universally was not. [evidence: EVIDENCE.md#one-method-over-many]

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
  the sidecar and `runs/<mol_id>/verdict.md` — not throughput. A number without a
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
                               literature.csv (see SIDECAR.md)
runs/<mol_id>/attempt_NN/      one folder per submission attempt
runs/<mol_id>/state.json       status + full history for this molecule
runs/<mol_id>/verdict.md       append-only per-molecule decision log, one
                               entry per decision (this molecule's audit trail)
templates/orca_casscf.inp.j2   input template
templates/job.sbatch.j2        SLURM template
manual/orca/text/              ORCA 6.1 manual chapters, greppable, marked by
                               section (see ORCA-KEYWORDS.md)
manual/anvil/                  cluster job-submission notes
database/literature.csv        reference database (see schema at top of file)
code/                          Python implementation of this policy (casscf_agent package)
```

**Four support files sit beside this one**, none loaded into context
automatically. Each says at its head when it must be read, and this file points
at each from the place the need arises: **`SIDECAR.md`** for writing a sidecar
at attempt 0, **`ORCA-KEYWORDS.md`** for any option the template lacks and
before building any mechanism, **`SCORING.md`** for pairing against a reference
at the end of a sweep — never mid-run, and never by a blind arm — and
**`EVIDENCE.md`** for why a rule says what it says, reached through the
`[evidence: …]` pointers below.

## state.json

One per molecule at `runs/<mol_id>/state.json`. **Read it at the start of every
cycle; if it does not exist, this is attempt 0 — create it.**

**No schema is reproduced here.** It runs to dozens of keys and grows as the
ladder does, so any example would be read as authoritative and be wrong.
`code/casscf_agent/state.py` and any converged run's own file are the schema;
`code/casscf_agent/config.py` is the authority for every threshold this file
quotes, and each is named beside its value so the two can be checked. If they
disagree, the code is what runs. Fields that carry a decision are defined where
that decision is made.

## Starting a new molecule: the sidecar

A geometry alone is not enough to start. `molecules/<mol_id>.xyz` needs a
`molecules/<mol_id>.json` sidecar giving at minimum `nel`, `norb`, `mults`,
`nroots` and `expected_active_elements`; `molecule_setup` and `init_state()`
refuse to run without them rather than invent an active space.

**Read `SIDECAR.md` in full before writing that file.** Nothing in it is
optional. It carries: the charge and multiplicity-parity check that comes before
the first submission (both free, both catching a failure unrelated to the active
space); `python -m casscf_agent propose` and what it does and does not settle;
what counts as **analogous** (same chemistry, not same atoms — chromophore for
anything without a metal); the `grounded_in` citation requirement and what it
does for rule F; `expected_active_elements`; building a described space with
AVAS rather than trusting the frontier; the **chemical-intuition fallback** and
its `grounding_type` flag; and sizing `nroots`.

The sidecar is read **once**, at attempt 0; from then on `state.json` carries
the run and the ladder mutates it. So the sidecar stays a record of what was
originally chosen, and is worth keeping accurate.


## Claude-driven only — autonomous mode is disabled

The programmatic ladder in `code/casscf_agent/decision.py` does **not** decide
what happens next. It exists as an executable statement of the policy and is run
for its *opinion*, but the call is the session's, grounded per molecule in
`literature.csv` and the ORCA manual as this document requires.

This is enforced in code, not merely advised: the auto-run entry points raise
`orchestrator.AutoModeDisabled`, their CLI subcommands no longer exist, and
`record_attempt()` records **facts only** — parsed result, orbital pointers,
energy and active-space history, scratch cleanup. It leaves `status` at
`running`, changes nothing about the space, roots or keywords, and writes **no**
`verdict.md` entry. The ladder's opinion is kept in `state.json.notes` prefixed
`Ladder ADVICE (not applied)` and in `diagnosis_history` as
`observed:<diagnosis>`, so it can never be mistaken for a decision taken.

The cycle is:

```
python submit_attempt.py --mol-id <mol_id>       # render + submit, no deciding
python -m casscf_agent wait --mol-id <mol_id>    # block until the job finishes
  ... read the .out; apply the ladder below yourself; write state.json;
      append your own reasoning to runs/<mol_id>/verdict.md ...
```

The `verdict.md` entry belongs to whoever made the call and must carry their
reasoning — an entry written by `decide()` would be an audit trail of the code,
not of the decision.

## The loop, one cycle at a time

1. **Pick up work.** For each `mol_id` with `status == running` (or new
   `.xyz` files with no `state.json` yet), do one cycle. Don't parallelize
   submissions for the same molecule — one attempt in flight at a time.

   **Explicit exception:** where
   the guess ordering is the *only* lever available — under `! UseSym`, on a
   step whose per-irrep active-space distribution is otherwise wrong (see
   rule D's guess-ordering discussion below) — both known orderings
   (energy-ordered SCF, occupation-ordered MP2 natural orbitals) may be
   submitted as separate, clearly labeled attempts at once instead of one
   after the other. Neither ordering reliably wins, so serial trial-and-error mostly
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
     TRAH, so this policy reaches that output style by being followed, and the
     mis-parse is quiet. [evidence: EVIDENCE.md#trah-output-parsing]
   - Natural occupations when the `N(occ)` line is absent. TRAH prints **no**
     `N(occ)=` line, which would silently disable *every* occupation-based check
     in the ladder. The occupations are not missing, only that summary line:
     `parsing` falls back to the `Determined orbital ranges:` block, which every
     orbstep prints, and slices those MOs out of the LOEWDIN populations already
     parsed. Use that **declared** range, never a filter for occupations that
     merely *look* fractional. [evidence: EVIDENCE.md#trah-output-parsing]
   - Final state energies (one per root/mult)
   - Natural orbital occupation numbers for the active space orbitals
     (the `N(Occ)` block under the CASSCF orbital section)
   - Any ORCA error termination (`aborting the run`, segfault, etc.)

6. **Decide.** Apply the escalation ladder below, in order. Take the
   *first* applicable action — don't stack multiple fixes in one attempt,
   so you can tell what actually worked.

7. **Log and loop.** Append an entry to `runs/<mol_id>/verdict.md`:
   timestamp, attempt, diagnosis, action taken, reasoning.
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

  [evidence: EVIDENCE.md#ci-weight-outlier]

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

## Identifying a computed state from its own output

This reads **our** output only — no reference, no key. It is needed while a
molecule is still running, because rule E's rank census and rule D's
mis-identification check both depend on it, and because a state you cannot name
is one you cannot judge. Pairing a named state against a reference is a
different job and lives in `SCORING.md`, which is read at the end of a sweep.

**Never infer a state's identity from its position in the window.** Energy order
is not identity: where a state the window should hold is missing, everything
above it shifts by one and every subsequent reading is wrong, with nothing
announcing it. Name states by character.

Four independent identification routes, roughly strongest first:

1. **Degeneracy** — strongest with no symmetry label. A state degenerate in
   the true point group must return at the same energy in the subgroup
   blocks the reduction names (linear-in-C2v: Pi = B1+B2, Delta = A1+A2,
   Sigma non-degenerate). It **confirms** a state with no other label, and
   **refuses** one that would otherwise be banked — a state that must be
   non-degenerate cannot be a computed *pair*, however close the energy. Make
   it the acceptance condition, written down before the job runs.
   [evidence: EVIDENCE.md#degeneracy-identification]
2. **Irrep from the CI configuration** — in an abelian group the irrep of a
   configuration is the product of the irreps of the orbitals that differ
   from the reference determinant, computable from the CI string alone with
   symmetry off. Earns its keep where several near-degenerate states share one
   donor with different acceptors (or vice versa), a family that energy order
   cross-matches with every residual still small and plausible. Script it once
   and reuse it — done by hand it is not applied consistently.
   [evidence: EVIDENCE.md#ci-derived-irrep]
3. **Transition-dipole polarisation** — each dipole component spans a known
   irrep in an abelian group, so from a totally symmetric ground state
   polarisation names the excited state's symmetry directly (ORCA prints
   DX/DY/DZ per root even with `! UseSym` off, free). Degrades with the
   point group: in C2v only one irrep is dark (nearly everything gets
   labelled); in D2h five of eight irreps are dark, mutually
   indistinguishable. Decide *before* dropping symmetry whether the target
   states are reachable by polarisation in this group.
4. **CI configuration borrowed from a sibling run** — weakest, since two
   runs order active orbitals independently, so a configuration string
   means something only inside one run (readback 4). Free test: a triplet
   cannot lie above the singlet of the same orbital excitation — if the
   borrowed mapping implies it does, the mapping is wrong.

**The totally-symmetric block is the least reliable place to read a degenerate
term's energy** — every other state of that overall symmetry lives there too.
Read the degeneracy check and the reported energy from the non-totally-symmetric
components, exclusive to the term.

**Symmetry and multiplicity together are still not an identity.** A molecule
routinely carries several states of one symmetry and multiplicity — a valence
n→π\* and a Rydberg n→3p can both be the second A2 singlet. Add the
donor/acceptor character the configuration itself shows before treating a
symmetry label as a name. **Where nothing disambiguates, say so** and record the
state unidentified: an honest blank is cheap, and a state named wrongly is
carried into every judgement that follows.

**Read the LEADING CONFIGURATIONS, not only the dominant one.** ORCA prints the
expansion for every root — governed by `TPrint` (default 1e-3) and `PrintWF`
(`0` for CFGs, `csf`/`det` for the full expansion, manual **3.13.3.5**) — so
this costs nothing and every finished run already has it. Taking only the
largest entry throws away the evidence that says whether the largest entry means
anything.

What the expansion tells you that the dominant configuration alone does not:

- **How well the state is described at all.** Weight concentrated in one
  configuration is a state the space represents cleanly; weight spread across
  several with nothing clearly ahead is a state the space is failing to
  represent, whatever the energy looks like.
- **Whether the state is genuinely mixed.** Two leading configurations of
  comparable weight and *different character* — say an n→π\* and a π→π\* — is a
  physically mixed state, not a defect. It cannot be labelled with one arrow,
  and forcing one is how a mixed state gets mis-assigned. Record it as the
  mixture it is.
- **Whether the window is the constraint.** If the leading configurations
  promote into the topmost active orbital, or out of the bottommost, the state
  is pressed against the edge of the window and the description is limited by
  where the window stops, not by the chemistry.

**Excitation rank, from the CI configuration.** The dominant configuration
against the **global** ground root gives rank directly — one orbital occupation
changed is a single, two is a double. Rule E's census depends on this. **A root
with no dominant configuration cannot be classified by rank at all**: where
weight is spread thin with nothing clearly ahead, the active space is poorly
defined, and that is fixed before the state is named rather than after. Related
symptom: two adjacent roots sharing the *same* dominant configuration at
comparable weight are one physical state split across two roots, which no
energy-based check sees.

**Parsing the energies, whatever they are later compared against.**

- **Parse NEVPT2 energies by the ROOT column, never by position** — NEVPT2
  reorders states relative to CASSCF. Successive attempts at this were wrong in
  different ways, each producing plausible output. **Check the ground state
  comes out lowest** before trusting any set of them — one line, catches nearly
  everything. [evidence: EVIDENCE.md#nevpt2-parsing]
- **Reference every block to the ground multiplicity.** A single-multiplicity
  run reports transitions against its own lowest root (a triplet-only block
  reports T→T gaps); combine blocks through absolute energies,
  `dE(m,k) = E(m,k) − E(ground_mult, 0)`.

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

- **TRAH will not stop when it is already converged.** Its own gradient-norm
  threshold is **1.00e-05** (printed in its `TRAH setting` block), 25x tighter
  than CASSCF's 2.50e-04; a block plateauing between the two iterates to its
  macro ceiling on converged orbitals and never reaches NEVPT2. Expect this on a
  noticeable minority of blocks, not as a rarity. Manual 3.13.3.2 documents **no
  settable CASSCF-TRAH tolerance** ("no need to play with any input
  parameters") — do not invent a keyword for it.
- **SuperCI_PT (the default) converges too slowly on hard cases**, exhausting
  `casscf_maxiter` with dE an order of magnitude above `etol` and aborting with
  "This wavefunction IS NOT FULLY CONVERGED". Opposite diagnosis, opposite fix.

→ **TRAH to converge, SuperCI_PT to finish.** If the diagnosis is *not
  converged* (large gradient), escalate to `orbstep TRAH`. If it is *converged
  but not stopping* (gradient below 2.5e-04 under TRAH), drop `orbstep` and
  restart from **TRAH's own orbitals** — not the original guess — under the
  default SuperCI_PT, which turns a full-walltime timeout into a job of tens of
  minutes. [evidence: EVIDENCE.md#converger-failure-directions]

  Note also that SuperCI_PT is the *documented* choice wherever active
  occupations sit at exactly 2.0 or 0.0 (manual 3.13.3.1: it "is robust with
  respect to orbitals that are exactly doubly occupied or empty", while
  SuperCI/DIIS/KDIIS "can struggle" with them). A rule-G Rydberg space is
  defined by orbitals at NOON ≈ 0, so reaching for TRAH there by reflex is
  backwards.

**D. CASSCF did not converge or converged to a chemically wrong state,
AND an orbital with the wrong character is sitting in the active space**
(e.g. a ligand σ/π orbital where a metal d-orbital should be, or vice versa —
tell from the orbital's dominant AO composition, or an occupation number that
doesn't fit the expected d-electron count)
→ Orbital rotation: add a `rotate {i,j,90}` pair swapping the wrong orbital
  with a correct one from outside the active space. Only from a starting
  `.gbw` that itself converged (even to the wrong space) — never rotate from
  a non-converged wavefunction, the indices aren't trustworthy.

D holds every lever on *which orbitals fill the window* — rotation (D.1), guess
ordering (D.2), AVAS (D.3) — plus how to read one attempt against another (D.4)
and the checks that police the result (D.5). One lever per attempt.

### D.1 Rotation

**Rotation needs `MOREAD` — ORCA runs no separate SCF for a CASSCF job.** The
output goes `INITIAL GUESS: MOREAD` straight into CASSCF with zero
`SCF CONVERGED AFTER` lines, so `%scf rotate` acts on whatever `MOREAD`
supplied with nothing re-converging it in between. Without `MOREAD` from a
`.gbw` you've actually inspected, `i`/`j` refer to orbitals nobody looked at.

**Manual 2.20.7** documents Rotate as "a subblock of the SCF block that allows
you to linearly transform pairs of MOs," for converging to a different state
"using the orbitals of a previous calculation" — a documented use, not a
workaround. **MOs count from 0**; `{MO1,MO2}` = 90° swap; 45° = 50:50 mix;
180° = phase change; `Operator1`/`Operator2` select spin for UHF (0=up, 1=down),
single set for RHF/ROHF. Rotating a *converged* set is the manual's own two-step
construction (3.13): optimize valence active orbitals by SA-CASSCF, then rotate
core/virtual orbitals in via `! NoIter` + `%scf rotate`.

**Under `! UseSym`, a rotation MUST stay within one irrep.** Orbitals are
symmetry-adapted and stored per-irrep; a cross-irrep swap corrupts the
assignment silently, converging normally with the total energy hartrees ABOVE
HF — variationally impossible, and the only symptom. The per-irrep active-space
counts can come out exactly matching the target *because* orbitals moved between
blocks, so **a per-irrep count is not evidence a symmetry rotation worked; only
an energy is.** It follows that rotation can never change the per-irrep
distribution (fixed by which irreps the frontier occupies); if the wanted space
needs a different distribution, rotation is the wrong tool — go to D.2.
[evidence: EVIDENCE.md#rotation-mechanics]

**Which converged `.gbw` to rotate from: best, not just latest.** A molecule can
converge to genuinely different electronic states across attempts (state-average
or intruder-state lock-on, not numerical failure), so chaining off whatever
finished most recently propagates whatever state it landed in. `state.json`
tracks `best_converged_gbw`/`best_converged_energy` (lowest ground energy among
converged attempts **at the current active-space size**) separately from
`last_converged_gbw` — prefer best when both exist. Scoped to fixed size and
reset on resize, since a larger space is essentially always lower.

### D.2 The guess ordering

**Before reaching for index permutation, ask why the wanted space isn't at the
frontier.** Usually the guess is HF orbitals, whose virtuals are energy-ordered,
so a high-lying correlating orbital (e.g. the last member of a conjugated π\*
set) sits above uninvolved orbitals. Manual 3.13 poses exactly this question
and answers it with natural orbitals from a correlated calculation, not
rotation — try that first.

**Natural orbitals: let the correlated density order the space** (manual 3.13).
MP2 natural orbitals are occupation-ordered, so orbitals that actually correlate
land at the HOMO-LUMO gap and the wanted space becomes contiguous — no
permutation needed, and the space is read off the printed occupations (clearly
off 2.0/0.0 at the gap) rather than guessed. Occupation ordering also tends to
keep a symmetry-degenerate pair adjacent, where energy ordering can split one
component in from its partner with nothing announcing it.

```
! RHF <basis> <basis>/C RI-MP2 [UseSym]
%mp2
  density unrelaxed     # unrelaxed suffices for guess orbitals
  natorbs true          # writes <basename>.mp2nat
end
```
then `! moread` with `%moinp "<basename>.mp2nat"` into CASSCF. Manual's index
rule: the first active orbital sits at `(nel_total - nel_active)/2` — check the
window landed where intended.

Two reasons to prefer this over AVAS: it needs no claim about *which*
atoms/orbital types build the space (so it works where AVAS has nothing to name
— sigma spaces, mixed spaces), and it **combines with symmetry**, which is what
makes a per-irrep active space reachable at all.

**The guess is a lever, and a PER-CALCULATION fact** — no separate SCF
intervenes (see `MOREAD` above), so a bad guess never self-repairs. Switching
**energy-ordered** (HF `.gbw`) ↔ **occupation-ordered** (MP2 natural orbitals)
has repaired wrong per-irrep distributions, grounds above HF, CI weight 1.00
non-correlating spaces, and states that couldn't form. **But measure the base
rate before defaulting to it**: across a batch of same-type deviations the swap
moved the per-irrep distribution only rarely, so confirm the readback moved
before crediting the guess.
[evidence: EVIDENCE.md#guess-swap-base-rate]

Three rules bound every ordering, this one and the two below:

- **Not a molecule-level preference** — two calculations differing only in which
  states they average can want *opposite* guesses, so re-derive per calculation
  from its own readback.
- **Acceptance is the realised space, never the energy** — no ordering
  guarantees both a sound energy and the wanted space, and judging on energy
  alone has recorded a cure that destroyed the space.
- **Under `! UseSym` the guess is the ONLY lever on per-irrep distribution** —
  within-irrep rotation can't change counts, cross-irrep corrupts. If the swap
  doesn't move the distribution, the space must be built by naming orbitals.

**A THIRD ORDERING EXISTS, and it is not a third swap: high-spin UHF natural
orbitals.** Both orderings above are built from a **ground-spin-state**
calculation, so "both orderings are spent" means both *ground-state* orderings;
a set from a different spin state is a different object. The motivation is this
project's recurring failure — orbitals a low-spin excited state needs are
unoccupied in the ground state, so nothing optimises them — and a high-spin UHF
promotes electrons into exactly those orbitals (Rydberg acceptors included), so
its natural orbitals carry them. [evidence: EVIDENCE.md#high-spin-uno-ordering]

`! UNO` (or `%scf UHFNO true end`) writes `<basename>.uno`, which manual
**3.1.2** says "is a normal gbw file that contains the geometry, basis set and
the UNO orbitals" — so `%moinp` reads it exactly like a `.mp2nat`. Adding
`! UCO` on the same `!` line prints the UCO overlap table, where a value below
~0.85 marks a spin-coupled pair (manual 3.1.3) — an independent read on
open-shell character from the same job. Record the guess job's own multiplicity:
promoting *A* electrons gives M = 2A+1, and the default A = 2 makes it a
**quintet** from a closed-shell ground state, which looks wrong at a glance and
is not.

**When both ground-state orderings are spent and the space is still wrong, stop
swapping** — two failures is evidence the guess isn't the variable; move to the
high-spin ordering, AVAS, or natural orbitals. Where neither ordering alone
gives both the right space and a sound energy, **combine rather than swap a
third time**: apply a D.1 rotation on top of whichever guess converged to the
sound energy. The space and the energy were never in conflict, only misassigned
to different starting points.

### D.3 AVAS — build the space from atomic orbitals

**AVAS constructs the space from target AOs instead of permuting indices**
(manual 3.13.7). Where the *nature* of the wanted space is known ("p orbitals
perpendicular to a conjugated plane", "five metal d"), `%scf avas` builds the
active orbitals by SVD for maximum overlap with those AOs. Nothing is swapped,
so no irrep-boundary hazard:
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

**For a π space use `type pz`, never hand-written `m_l`** — `m_l` is defined in
the frame, not the molecule, so it is right only if the perpendicular direction
happens to lie along the named axis. `type pz` takes all three p AOs per centre
and weights them by the molecule's own principal axis of inertia (manual
3.13.7), deriving the π direction from geometry — no bookkeeping, and it works
for non-planar/curved π systems:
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

**Three things travel with AVAS.**

1. **It overwrites `nel`/`norb`.** They become *outputs*: a cited `(n,o)` is a
   **check** on the derived space, never an input that survives as requested.
   Read the derived `CAS(n,o)` back — independent agreement on "which atoms,
   which orbital type" is real corroboration, disagreement localises the problem
   to one molecule. Naming atoms and orbital type is also the standard repair
   for "right space, hartrees above HF": where a small window realises the exact
   per-irrep counts and still sits Eh above HF, the fault is in **inactive**
   occupations, unreachable by any active-space keyword — and it has repaired
   that every time tried.
2. **The selection threshold is part of the space definition.** `tol` (default
   0.4, i.e. SV > 0.4; method authors recommend 0.05–0.1) — a different
   threshold is a different space, so quote it when reporting a derived one. It
   is rarely the actual lever: for a well-defined space the SVD eigenvalues
   separate by two orders of magnitude, so any threshold in between gives the
   same answer. **A space too small is almost always too few targets, not too
   high a `tol`** — check the printed eigenvalues before touching it.
3. **AVAS cannot combine with symmetry.** ORCA refuses outright ("Sorry!"), and
   chaining doesn't rescue it: AVAS orbitals fed into a later `UseSym` run are
   discarded and re-derived from the frontier (`GuessMode=FMatrix` diagonalises
   in the symmetry-adapted basis), and `GuessMode=CMatrix` was tested as the one
   config that could have rescued it — **the route is closed**. The real
   requirement is that orbitals fed in must themselves have been generated under
   symmetry: natural orbitals qualify, AVAS doesn't, which is why D.2's
   two-stage route is how a per-irrep space actually gets built. Giving up
   symmetry also makes state selection identification by character (see
   "Identifying a computed state from its own output").

[evidence: EVIDENCE.md#avas-construction, EVIDENCE.md#avas-symmetry-chain]

**Size before submitting:** `|A|` target AOs bound the space at `2|A|` (at most
`|A|` occupied + `|A|` virtual carry weight) — a hard ceiling. A ring
contributes at most one minimal-basis p-AO per centre, so naming every
conjugated atom still caps the derivable π space at one pair per atom, and where
the chemistry wants more π orbitals than the ring has atoms AVAS **shrinks** to
fit rather than erroring. That caps orbital *count* for any character, valence
included — distinct from "can't reach diffuse orbitals". Where a space genuinely
needs more than the minimal basis provides, `orca_loc` localization reaches past
the `2|A|` ceiling, at the cost of reading composition by hand instead of size
automatically: HF guess → identify the target block's orbitals by composition
(not an assumed axis/irrep shortcut — a core orbital can share an irrep block
with the valence orbitals targeted) → bring them adjacent with
`! moread noiter` + `%scf rotate` → `orca_loc` on the occupied and virtual
portions separately → feed the localized `.gbw` into CASSCF.

**Name only the centres that carry the space; don't add lone pairs by brute
force.** `center` is explicit — a conjugated π space is exactly the conjugated
atoms. Targeting *both* in-plane p orbitals on a heteroatom to reach its lone
pair adds a surplus pair every time (only one is the lone pair, the other is the
sigma framework), and a few nitrogens can push the space through the
CI-dimension cap. The manual's own π example includes N/O as π centres and never
targets their lone pairs.

**Whether a lone pair belongs is chemistry, not a default.** A five-membered
aromatic's heteroatom in-plane lone pair sits in the sigma framework, outside
the chromophore — π alone is correct. An azine's ring-N lone pairs carry n→π\*
states and must be included, or the state can't be described at all (energies
come out systematically high). Decide from the states being computed.

**When it belongs, target ONE in-plane p per heteroatom, direction set by
coordination:**
- **≥2 bonded neighbours** (ring N): n orbital along the in-plane bisector,
  pointing away from the neighbours.
- **Exactly 1 bonded neighbour** (carbonyl O, thione S): n orbital
  **perpendicular to the bond**, in-plane. The along-axis orbital is the sigma
  lone pair and doesn't participate in n→π\*; a bisector degenerates to the bond
  axis here and picks the wrong one.

Check every heteroatom's coordination before naming a direction — expect a few
eV of error on this choice, not hundredths, since the wrong orbital substitutes
one the target states don't use. Three mechanical constraints follow:

- **Build the frame to suit the `m_l`** (a lone pair needs `m_l`; `type pz`
  can't express it). Rotate so the plane normal is z (π → `m_l 0`) and the
  lone-pair axis is x (n → `m_l +1`), then target `m_l 0` on every π centre and
  `m_l +1` on heteroatoms only. One lone pair per heteroatom added to a π system
  of `p` orbitals/`2q` electrons gives exactly `(2q+2h, p+h)` for `h`
  heteroatoms — predictable before submitting, checkable against the derived
  space after.
- **A lone pair can't have its own AVAS `system`.** Doubly-occupied and
  non-bonding, it offers the SVD only occupied orbitals, no virtuals — ORCA
  refuses (`NO VIRTUAL ORBITAL selected by AVAS!`) and the run dies. Put lone
  pairs in the SAME system as the π orbitals, whose virtuals balance the space;
  a π set of 3+3 plus two occupied n orbitals is valid, the two n orbitals alone
  are not. Per-system `norb`/`nel` doesn't rescue it.
- **The method only reaches collinear lone pairs** — one `m_l` is one axis, so
  it works when every targeted lone pair shares a direction (single heteroatom
  always; two on opposite ring sides often) and fails for 3-/4-N rings and
  1,2-/1,3-substituted ones, whose lone pairs point along different in-plane
  directions no single `m_l` captures. Check directions before assuming; where
  they disagree, define the space some other way.

**AVAS drift: the space is built correctly and then lost during optimisation** —
the dominant AVAS failure in practice, invisible to every energy-based check
(drifted wavefunctions are healthy: below HF, plausible CI weight). The
optimiser rotates one active orbital out and pulls a different one in; what
changes is *which state you compute*.
→ Read `LOEWDIN REDUCED ACTIVE MOs` on every AVAS run; check each active
  orbital still carries the built character. A displaced orbital shows up in
  the **inactive** block (distinguishes exchange from mere contamination).
→ Run the space-survival SVD on **every** AVAS-seeded convergence
  unconditionally, before trusting energy or CI weight — checking only when
  something already looks wrong misses drift by construction.
→ Cure: `orbstep SuperCI` + `switchstep DIIS` + `ShiftUp 2.0` + `ShiftDn 2.0`
  (manual 3.13's own level-shift pairing). The cured ground also comes out
  substantially deeper — not an accuracy trade. The shift alone is
  insufficient; the converger change does the real work.
→ Judge the cure per molecule (active orbitals still carry declared
  character, ground stays below HF, target state still identifiable), never
  sweep it — a cured space can still put the wanted state outside the
  window, a mis-pairing to refuse, not fix.
→ Do not explain drift via `Ext-Act`/`Act-Int` subspace separations — a real
  correlate, refuted repeatedly as the fix. Use the remedy, not the
  explanation. [evidence: EVIDENCE.md#avas-drift]

**Two keyword traps.** `ShiftUp`/`ShiftDn` are discouraged under the default
SuperCI_PT (manual 3.13: "not needed and highly discouraged") — setting a shift
without changing the converger tests nothing, which is why the drift cure
changes both. And `Note: SuperCI(PT) will ignore FreezeIE, FreezeAct and
FreezeGrad` — the whole `Freeze*` family is inert under the default converger.

**`ActConstraints`** (manual 3.13) answers "did the space drift?" yes/no and
returns no repaired number — its abort *is* the yes. Set to `1` it maximises
overlap with the starting active orbitals and aborts rather than drifting
quietly; default is `2` (natural orbitals) under SuperCI. It validates only what
happens *after* the guess, so it is no protection against the D.1 irrep error.
Treat it as a diagnostic only. [evidence: EVIDENCE.md#actconstraints]

### D.4 Reading one attempt against another

**Compare like with like: CASSCF against CASSCF, never against NEVPT2.** Reading
a CASSCF energy from one attempt against a NEVPT2 energy from another
manufactures an apparent state-switch out of the dynamic-correlation correction
(~1 Ha for an ordinary organic) — far larger than any real state-switch (tens of
mEh at the same active space) and easily mistaken for it. `parse_orca_output`
keeps `state_energies` and `nevpt2_state_energies` separate for this reason.

**Diagnose a state-switch by internal contradiction, not a remembered number:** a
smaller active space converging *below* a larger one that contains it is
variationally impossible — one of the two found a worse minimum. Needs no
history, just the two runs in hand.

**A reseed's recovered energy is itself a measurement.** Reseeding two same-size
attempts from each other's converged orbitals and checking how much of their
energy gap transfers distinguishes "same solution, different quality" (gap
closes — genuine repair) from "different minima, each locked in" (little closes
— the better energy isn't reachable from the worse attempt at all). Judge by
*fraction of gap recovered*, not whether the reseed completed.

**Fix for a heterogeneous cited space that state-switches** (e.g. "valence π +
lone pair + two σ + four sp Rydberg"): two-stage buildup, not a fresh guess —
converge the π core, then grow to the cited size via `MOREAD`. A fresh guess at
full size has no way to place diffuse Rydberg orbitals sensibly and the
optimizer settles worse. This deliberately inverts rule E's fresh-guess default,
and only there.

**A negative error is not a sizing problem.** Under-correlating raises
excitation energies, so an undersized space shows values too *high*. A value
below reference, or one that worsens as the space improves, points elsewhere —
check the state's identity first — the dominant CI configuration, per
"Identifying a computed state from its own output" — and its pairing at scoring
time. Diagnose it separately: folded
into a class average it cancels against positive errors and hides both.

**A residual of several eV is almost never an accuracy problem, and the two
levels of theory tell you which it is.** Where the residual is large at *both*
CASSCF and NEVPT2, with the same sign and similar size, the wavefunction is
describing a **different state** — a pairing or coverage failure, and no
correlation treatment or space change will close it. Where CASSCF is close and
only NEVPT2 is far out, that is a PT2 breakdown on a sound reference, which is
rule H's gate and rule E's fix. Measured on the character-matched results, the
multi-eV residuals are overwhelmingly the first kind, negative, and on ordinary
valence single excitations — so reading them as "the space needs work" sends
active-space effort at a mis-identification. Make this check before any
resizing decision driven by a large residual.
[evidence: EVIDENCE.md#coarse-key-pairing]

### D.5 Composition check — on every clean convergence

Runs whether or not something looks wrong. Every occupation-based test elsewhere
only looks at orbitals already suspicious by NOON, missing an orbital at
ordinary mid-window occupation that is nonetheless built from an atom with no
business in the space. The tell: unremarkable occupation, most Löwdin weight on
hydrogens, inside a space whose rationale is heavy-atom σ/π/n. Only composition
catches it.

**All three checks skip any orbital in `state.diffuse_active_orbitals`** — rule
G places diffuse orbitals deliberately, and every check here would evict them
correctly for a valence space and wrongly for one that declared it wants them.
Exemption is by explicit MO index only; unset/empty changes nothing.

→ **Element check**: for every active orbital, sum total Löwdin weight on
`state.expected_active_elements`. Below `MIN_EXPECTED_ELEMENT_WEIGHT_PCT`
(**50%**, `find_weight_mismatch`) it's built more from undeclared than declared
atoms — rotate it out for a same-side candidate (occupied-like for
over-occupied mismatch, virtual-like for under-occupied) carrying an expected
element from just outside the window, same rotation mechanics, restarting from
the last converged `.gbw`. One swap per attempt, checked *after* E's
boundary/root-count sub-checks (size before identity). **Element, not shell;
summed, not dominant-row**, and 50% is deliberately permissive — majority
declared character passes. Never inferred by majority vote over the space's own
orbitals; `expected_active_elements` records what was *claimed*, checking result
against stated intent. Set it in every new sidecar (costs nothing extra); left
empty the check is silently skipped, not guessed at.
[evidence: EVIDENCE.md#composition-check-calibration]

→ **Shell check** (derived, not declared — element weight can't see wrong
angular character on the right element, e.g. a σ-type C 2s in a pure-π carbon
space): the **space** must be ≥`SPACE_SHELL_DOMINANCE_PCT` (**70%**) one shell
letter by total weight before any orbital is judged (a mixed σ/π/n carbonyl
space never qualifies, check stays silent); an orbital below
`MIN_ORBITAL_SHELL_WEIGHT_PCT` (**30%**) of that character is flagged — 30%, not
50%, because sp hybridization splits ~50/50 s:p.
[evidence: EVIDENCE.md#shell-floor] **Prefer the irrep when symmetry is
available** — Cs/C2v/D2h state σ-vs-π directly via the `Irrep` column, no
threshold or hybridisation ambiguity; use the weight floor only for C1 or
deliberately mixed-irrep spaces. Known limitation: a genuine s-type lone pair in
a p-dominant space is flagged too and is legitimate — treat a shell flag on a
lone-pair-like orbital as a hypothesis to check, revert if the rotation makes
things worse; symmetry removes this failure mode outright.

→ **Atom check** (geometry-derived, leave-one-out — atoms can't be settled by
majority vote since a spectator-contaminated space includes the spectator in its
own majority): coordinates parsed from the `.out` (matches ORCA's Löwdin
numbering). For each active orbital, recompute the **active core** from the
*other* orbitals only — atoms carrying ≥ `ACTIVE_CORE_WEIGHT_PCT` (**20%**) of
the *largest single contributor* (scale-free, not share-of-total, since an even
split means something different for a diatomic than for a large fused-ring
system). Allowed = core +
everything covalently bonded to it, per-element-pair from Cordero covalent radii
× `COVALENT_BOND_TOLERANCE` (**1.2**) — a single global cutoff fails ordinary
heavier-element bonds (Cu–Cl, Zn–S, Al–C all sit near/above 1.9 Å, collapsing a
diatomic's core to one atom). An orbital drawing under half its weight from that
neighbourhood is a spectator; replace with the nearest genuine participant.
**Leave-one-out is what makes this work** — pooled over the whole space a real
spectator clears the core threshold on its own weight and renders everything
trivially allowed. [evidence: EVIDENCE.md#leave-one-out]

  Note that **ORCA already prints a bond list**, and know that before extending
  the radius table: every run writes `LOEWDIN BOND ORDERS` (manual **5.1.2**)
  and `Mayer bond orders` (manual **5.1.4**), both on by default, each already a
  thresholded "what is bonded to what" list of the shape this check builds by
  hand. **Not a swap to make silently** — the radius test is geometry-derived
  and so independent of the wavefunction under examination, while a bond order
  comes from that run's own density. But when the Cordero table next fails on a
  heavy-element pair, compare it against the printed bond orders on that
  molecule rather than widening the tolerance again.
  [evidence: EVIDENCE.md#bond-order-vs-radius-table]

→ **Two optional fields close remaining blind spots** (element alone can't see
wrong character on the right element, or a spectator standing in for a specific
atom): `expected_active_shells` (AO shell types `s`/`p`/`d`/`f`; largely
superseded where symmetry gives the irrep directly — keep for C1) and
`expected_active_atoms` (0-indexed, ORCA's LOEWDIN numbering). Neither inferred
by majority vote; set only when the sizing rationale pins down shell/atoms.
Second-pass checks, tried only when the weight-based check finds nothing.
**`expected_active_atoms` has a delocalization trap**: all three dimensions
derive from a *single dominant* Löwdin row, meaningful for a localized orbital
but not for a delocalized one, whose "dominant atom" is decided by noise —
declaring a *subset* of a conjugated system flags a perfectly good π orbital.
This is a symmetry problem in disguise: under `! UseSym`, check the irrep, not
the atom. Declare every atom the orbitals are genuinely delocalized over, or
none at all; prefer empty for delocalized π systems, whose real value is
catching a localized spectator standing in for the chromophore atom it
represents. [evidence: EVIDENCE.md#composition-check-calibration]

### D.6 Blocks

**Run both multiplicities in ONE job when a triplet is the target.** A
triplet-only block reports gaps from its own lowest triplet, not from the
singlet ground, and its lowest root sits above closed-shell HF by construction —
the HF gate becomes inapplicable, not failed. Joining blocks restores both gates
and puts singlet+triplet in **one orbital set**, the precondition for comparing
their configurations at all: matching a triplet against a *sibling run's* CI
string has picked a different root than matching within its own job (NOON
ordering exchanged two orbitals) — a textbook readback-4 case.

**E. CASSCF converges cleanly, but the requested space — orbitals or roots —
is clipping correlation**

**The orbital-count test scans the extremes of the space *by value*:** the
**most**-occupied active orbital below `EDGE_OCCUPIED_MIN` (**1.95**), or the
**least**-occupied one above `EDGE_VIRTUAL_MAX` (**0.05**) — `max(noons)`/
`min(noons)`, not `noons[0]`/`noons[-1]` (identical when ORCA's ordering is
monotonic, strictly more conservative otherwise). It is deliberately not a
per-orbital test: those thresholds delimit the *correlated* range, so "is any
orbital correlated" is true of every healthy space and would expand every
molecule until budget ran out — only the manifold's **edges** carry the
"correlation is being clipped" signal. Do not reinstate a "band" test firing on
orbitals *just outside* the window; it is anti-correlated with the truth.
[evidence: EVIDENCE.md#rule-e-band-test]

**The occupied side is unreliable, and this is enforced in code.** A low
most-occupied NOON means that orbital correlates strongly — it does *not*
mean another correlating orbital sits below it, and often the opposite (inert
σ beneath, indistinguishable from the true edge since every inactive orbital
sits pinned at 2.0). Measured, the occupied-side branch has returned an
inert orbital every time it fired. So an occupied-side expansion records what
it expanded from (`state.pending_occupied_expansion`) and is settled on the
**next** attempt: if the space then holds an orbital at or above
`INERT_AFTER_EXPANSION_NOON` (**1.99**), it's a passenger, the expansion is
undone, and `occupied_expansion_exhausted` suppresses that side for the
molecule thereafter — evaluated *before* rule E can fire again, so a useless
expansion can't chain into another (costs two attempts, buys landing at the
space actually believed correct). **The virtual side is sound and stays
live** — virtuals run upward in a continuum, so "more above" is a safe
inference.

→ Expand `norb` (and `nel` if occupied) by the flagged orbital, resubmit from
  this attempt's converged `.gbw`. Minimum increase (usually +1), never jump
  straight to a much larger space.

**This rule, not the sidecar, owns how big the space ends up.** A space built
from stated chemical intent (AVAS target AOs, a cited orbital description) is
the *minimal* space spanning that intent — the right thing to start from,
not a claim it's large enough. Growing it is this rule's job, driven by the
converged orbitals, not by matching some other study's larger `(n,o)` — two
same-size spaces are not the same space, and a published count doesn't say
which orbitals were added or why. Start minimal, let the evidence decide.

**Except where the space itself is a control** — reproducing a citation's
stated `(n,o)`, or any comparison holding the space fixed while something
else varies. Rule E is suspended there: a correctly reproduced minimal space
routinely shows both boundary NOONs inside the correlated range (a space
spanning a real chromophore usually *does* correlate at both edges), and
expanding changes the question in the direction that flatters the result. Say
in the notes that rule E was checked and declined, and why.

**The evidence cannot be the total energy** — a larger space is essentially
always lower variationally, so a lower energy is guaranteed and carries no
information about whether the expansion was worth it. What does: the
boundary NOONs already tested; the **excitation energies** (not monotone in
space size — when an added orbital stops moving them, it's stopped
mattering); and rule E's own occupied-side revert. An expansion that lowers
total energy while leaving every excitation energy and boundary NOON
unchanged bought nothing but CI cost.

**Root-count sub-check, same rule.** `nroots` can truncate a near-degenerate
group mid-way instead of stopping at a natural gap. For each multiplicity,
take the top root of its requested window (from ORCA's `SA-CASSCF TRANSITION
ENERGIES` table) — if the gap to the root just below is under
`config.NROOTS_EDGE_GAP_EV` (**0.3 eV**), the window likely stopped inside a
near-degenerate manifold. (0.3 eV is calibrated, not analogical, and is well
under typical valence spacing. [evidence: EVIDENCE.md#nroots-bound-figures])

**THE GAP TEST DETECTS TRUNCATION, NOT ABSENCE — and absence is the bigger
failure.** The check above fires only when the window's top root has a *close
neighbour*. A window that stops cleanly, well below states the reference does
list, never trips it. Measured across an arm, the largest group of reference
states never produced were **simply outside a window whose top gap was
unremarkable** — more than the space could not build, and far more than were
missing a multiplicity block. Truncation is the rarer problem; stopping short is
the common one, and nothing here was looking for it.
[evidence: EVIDENCE.md#coverage-failure-modes]

→ **Add a structural floor, checked before the gap test.** From the *realised*
  space (readback 3), with `o` active orbitals below the frontier and `v` above,
  the low manifold holds on the order of `o*v` symmetry-distinct single
  excitations per multiplicity. Where the requested `nroots` is far below that,
  the window is not near the end of the manifold whatever its top gap says.
  Widen on that ground, and say in the verdict that the trigger was the floor
  and not a gap.

**Do not read this as "request more roots everywhere."** Measured on the same
arm, the median request already *exceeded* the reference's median state count in
every multiplicity. The shortfall is not uniform — it concentrates in dense manifolds (azines,
open-shell radicals), where the worst cases requested well under half the states
the manifold holds. A blanket increase would dilute every well-behaved molecule
to fix a minority, which is what the narrow-window finding above forbids. `o*v`
is the discriminator: small for a carbonyl n->pi\*, large for exactly the
systems that failed.

**And size it at attempt 0, because +1 per attempt cannot catch up.** This rule
expanded one root per attempt, while the measured shortfall on the molecules
that fail is several roots — the budget was spent before the window arrived,
every attempt a full job. That is fixed below by tying the step size to the
trigger, but the cheaper move is still to size to the floor at attempt 0 rather
than to discover it converged. Where the floor says the manifold is dense, ask
for it at attempt 0 rather than walking there.

**A doublet ground state has a low-lying QUARTET manifold — run a block for
it.** Nothing else in this file prompts that, and it was the single most
systematic omission measured: **every one of the 39 "no block of that
multiplicity" misses was a quartet on an open-shell doublet**, where `mults 2`
was run alone. It is the cheapest fix available in this rule — one extra block, no
change to the space. Decide it from the configuration, as for any spin manifold;
do not infer it from whether a reference happens to list quartets.

**Bare atoms are a known weak spot**: with no point-group symmetry, an
isolated atom's degenerate p/d/f manifolds and Rydberg series appear as
separate SA roots with near-zero gaps, so "one more root" can recur
indefinitely — every check here is locally correct, but the assumption that
a stopping gap exists above the wanted states doesn't hold for a bare atom.

**Under symmetry this check changes meaning.** With `! UseSym` the roots in
a block are the lowest of that multiplicity *and irrep*, so the top-of-window
gap is within one irrep — small says nothing about other irreps, large
doesn't mean complete (the next overall state may sit in a different block).
Judge per irrep; reach other irreps by adding blocks, not by widening one.

**A degenerate state split across abelian blocks: fix the SPACE before root
counts.** In any group with genuinely degenerate irreps (linear, or E/T
levels), ORCA works in D2h or a subgroup, so a degenerate state arrives as a
*set* of one-dimensional blocks that must return the same energy. Two causes
when they don't, fixed in this order: (1) **unbalanced state-average** —
ORCA weights the multiplicity **blocks** equally by default, and the roots
inside a block share that block's weight (manual 3.13: *"the program by
default chooses equal weights for the multiplicity blocks. Roots within a
given block have equal weight"*). So unequal `nroots` across the two
components' blocks gives their roots *unequal* weight — a 1+2 split is
weighted **0.50 / 0.25 / 0.25**, not a third each — which unbalances the
averaged density; matching counts is one variable, one job; (2) **unbalanced
active space** — if those blocks hold different active-orbital counts, no root
count reaches that. **Read the realised per-irrep counts before touching
`nroots`** — on a balanced space, symmetrising counts has repeatedly closed
splits of a few tenths of an eV to the meV level; on an unbalanced one the same
change is
*guaranteed* to do nothing (readback 3 would have shown this for free).

**That per-block convention is a CONTROL whenever you are reproducing another
code, and it hides in plain sight.** It is invisible while every block holds
the same number of roots and decisive the moment they don't, so it can sit
behind a whole class of residuals that look like active-space error.
`bweight` set proportional to each block's root count restores
equal-per-*state* weighting (`bweight 1,2` on a 1+2 split gives every root
1/3); `weights[i]` arrays give per-root control, and ORCA normalises to unity.
So before attributing a residual on an unbalanced state-average to the space,
establish which convention the reference used — and say which one you used.

**The signature is a residual that sorts by state-average shape, not by
chemistry.** If the balanced state-averages in a set reproduce their reference
and only the unbalanced ones are off — same molecule, basis, geometry and space
— suspect the weighting convention before touching an orbital. It is the
cheapest thing in this file to test: one keyword, one job, and it either
collapses the residual or rules itself out.

**Weights are a lever on the REALISED ACTIVE SPACE too, not only on energies —
so a per-irrep space that the default weighting fails to realise is a cue to
vary the weights, never a reason to stop computing it (user decision).**

A published per-irrep space that ORCA's default state-average does not reproduce
is **not** thereby unreachable. The weights change the averaged density; that
density sets the active natural orbitals' occupations; and those occupations
feed the orbital ordering any subsequent window is cut from. So sweep the
weights and read back the realised space each time, the same way you would sweep
a guess ordering — and do **not** shortcut it with "the space is frozen from the
guess before averaging, so weights cannot matter", which is true of a single run
in isolation and false of the staged construction these spaces are actually
built by. [evidence: EVIDENCE.md#state-average-weighting]

Practically: when the realised per-irrep counts miss the published ones,
`bweight` and `weights[i]` join the guess orderings on the list of things to
try, and each attempt is judged on the **readback of the realised space**, not
on an energy. Only when that list is genuinely exhausted — every weighting
tried and reported — does "not realisable" become a finding rather than a
guess.

**Verify it engaged, and judge it on the right quantity.** ORCA prints the
weights it actually used (`BLOCK n WEIGHT=`, and `ROOT=k WEIGHT=` within each
block) — read them rather than assuming the keyword took. And expect the
correction to RAISE the ground root, because the orbitals now optimise a
different average: a state that carried more of the averaged density before
carries less after. That is not a worse minimum. Judging a weighting change by
ground-state energy rejects the correct answer, so the acceptance condition is
the reproduced excitation energies and the shifted active occupations, never
the total energy.
Where a split survives at matched counts on a balanced space, that itself is
evidence this manifold can't be assembled from independently averaged
one-dimensional blocks — take it as the signal for the complete-manifold
treatment below, not something to keep patching block by block.

When growing or rotating a space that must carry a degenerate state, **add
or drop both components of a degenerate orbital pair as a unit** — leaving
one component active and its partner out structurally cannot support the
degeneracy, whatever the state-average balance. And where the two components
of one nominally degenerate state come back with *different* CI excitation
rank (one single, one double), that mismatch alone is decisive evidence the
fault is the space, not the root count — a genuine degenerate pair is one
physical excitation through two symmetry blocks and can't differ in orbitals
changed. Check rank first; it's sharper and cheaper than the energy gap.

→ **The step size follows the trigger, and the two triggers differ.**
  Resubmit from the same converged `.gbw` either way — the orbital space is
  unchanged, only the averaging, so no fresh guess is needed. If both sub-checks
  fire together the orbital-boundary fix takes priority, and one change per
  attempt still applies.

  - **Gap trigger** (the top of the window has a close neighbour): **+1 root for
    that multiplicity only**. You are probing the edge of a manifold whose
    extent you cannot see, so each step is a measurement and the next gap tells
    you whether to take another.
  - **Floor trigger** (the window holds far fewer roots than the space can
    support): **go to the floor in one step.** The shortfall here is not
    unknown — it is computed from the realised space before submitting — so
    walking to it one root at a time spends the attempt budget to rediscover a
    number you already had. Widening the average is also not variationally
    self-rewarding the way enlarging `norb` is, which is why "never jump
    straight to a much larger space" governs orbitals and not roots.

  **This is why the budget needs neither raising nor an exemption for root
  widening.** An exemption would uncap the one action in this rule that can
  recur indefinitely — see the bare-atom case above, where "one more root" never
  terminates — and the only non-counting category, infrastructure failure, is
  justified by the run never having been performed, which is not true of a
  widening attempt: it ran, and it returned states. Raising the budget globally
  would pay across every molecule to fix a minority and would still be walking.
  Arrive at the right window instead.

**WHERE THE EXPANSION SAYS THE DESCRIPTION IS INADEQUATE, COMPETE TWO SETUPS AND
DECIDE ON INTERNAL EVIDENCE.** The identification section's read of the leading
configurations is the trigger, and it is cheap enough to run on every converged
root. Escalate to a second calculation only on what it shows:

- no dominant configuration;
- two roots sharing the same dominant configuration at comparable weight;
- leading configurations pressed against the window edge;
- leading configurations of comparable weight and different character, where the
  mixture may be physical or may be the space failing to separate two states.

→ **Run the same target states under two named, fully-specified setups** —
  differing in one thing, per the isolate-variables rule — and argue the
  comparison out in `verdict.md` before banking either. This is the same
  already-determined fork the guess-ordering exception allows to be submitted in
  parallel: two candidates being tested, not two guesses at what to try next.

**Decide it on INTERNAL evidence only.** Every criterion below reads the runs
themselves, so the judgement stays valid in an arm with no reference and stays
auditable by another chemist from the same output:

- **weight concentration** on the target root — the better description
  concentrates it;
- **donor and acceptor properly inside the space**, not at the window edge;
- **symmetry consistency** — the irrep from the CI configuration agreeing with
  the transition-dipole polarisation;
- **degeneracy partners** returning at the same energy where the point group
  requires it;
- **stability of the state across the two setups** — a description that barely
  moves is converged with respect to the thing that was varied; one that moves
  by volts was never determined by it;
- **the readbacks** — ground below HF for the same species, healthy ground CI
  weight, realised space as intended.

**What must not settle it: agreement with an expected answer.** Not a reference
energy, not a remembered magnitude, not "the one that looks more like the
literature". That is the fitting-to-answers this file forbids, and it is
especially tempting here because two candidates invite picking the closer one.
If the internal evidence does not separate them, say so and record both — an
undecided fork honestly reported is worth more than a coin flip presented as a
finding.

**FIRST ASK WHICH REGIME THIS IS** — the root count is set two entirely
different ways:
1. **Open-shell d/f manifold** — not a judgement, it's the configuration; go
   to the manifold rule below, and the bound in (2) never applies here.
2. **Everything else** — few, well-separated low-lying states; bound the
   state-average and split past the bound.

**Open-shell d/f manifold: take the COMPLETE set of states, equally
weighted** — not "how many roots" but "what does the configuration
generate." d^n in five metal d orbitals, f^n in seven f orbitals; the
multiplicity-resolved counts follow combinatorially, and an open f shell
legitimately generating hundreds of roots across its multiplicities is
correct, not excess. `code/literature_check.py` recomputes this against
whatever database is in use, so the claim is checkable. This also disposes
of the symmetry complication rather than solving it: D2h is abelian, so a
manifold degenerate in the true group spreads across several irreps, but
taking every state of the multiplicity includes every component regardless
of how D2h splits them. **Never use irrep selection on a genuinely
degenerate manifold.**

**Widen for coverage, never for accuracy** — two different reasons to add a
root, only one works. If the target is **not in the window** (the block's
roots step past the reference with nothing between, or its lowest root is
demonstrably a different state), more roots is the only thing that helps,
and has repeatedly turned large negative errors into small positive ones. If
the target **is** in the window and merely inaccurate, more roots dilutes
the orbitals across states with no reason to share them and makes it worse.
Recognisable coverage pattern: **two calculations differing only in which
states they request return the same lowest root in a shared block**, and one
is scored against a reference belonging to the other — one extra root
resolves both. Test any large negative error on a labelled block against
this before touching the space; it's a coverage failure wearing an accuracy
failure's clothes.

**A block whose two lowest roots straddle a target by a wide margin with
nothing between is not mis-converged — it's missing the orbital that state
needs.** A block can't omit a state strictly between two of its own roots
unless the space has no orbital to build it from; no amount of extra roots,
converger or guess change produces a state the space structurally excludes.
Treat a wide empty bracket as an orbital-count sizing question, not a root
or convergence question. Cheap test: rerun with `nroots` raised well past
the diagnosis. If the target still doesn't appear, it was never reachable by
roots alone — the space lacks the orbital.

**A target that is itself a doubly-excited state needs this check before
either "widen" branch.** A frontier window can keep returning only
single-excitation roots at any practical root count if the next slot is a
genuine double — a state-average built from singles of the reference has no
route to it. Read the ground root's CI weight first (readback 2): healthy
correlation is a precondition for a double to appear at all, and if two or
more root-count increases each return zero rank-2 states, that's the
stopping signal — the state needs a space/window built to carry a double
directly, not a third identical increase.

**But that check presupposes you already know a double is there. So run the RANK
CENSUS on every converged run, unconditionally.** Rule G made exactly this
correction for Rydberg states — *"whether a molecule has low-lying Rydberg
states must come out of the probe, never go into it, or the rule becomes
circular"* — and the identical argument applies here: nothing in rules A–H can
discover an unsuspected double. E's edge tests read boundary NOONs, which a
missing double does not move; the root-count sub-check widens a window that can
keep returning only singles; D evicts on composition, which a double does not
offend; and H then signs off on states that were never computed.

**Unlike rule G, this costs no probe job.** Rank is not hidden — the CI
expansion is printed for every root on every converged run (see "Identifying a
computed state from its own output" for the print controls and for what else the
expansion tells you). The census reads output already on disk.
[evidence: EVIDENCE.md#rank-census-unconditional]

→ **Census**: for each root, compare its dominant configuration with the
  ground root's and count how many orbital occupations differ — one = single,
  two = double (the classification defined under "Identifying a computed state
  from its own output", applied at decision time where it can still change what
  you run). Record the rank distribution of the window in
  `verdict.md`, per calculation.
→ **A window containing zero rank-2 roots is a FINDING, recorded as such** —
  never silence. It says either that this molecule has no low-lying double
  (correct, and it cost nothing to establish) or that the window cannot
  build one. Which, is decided by the next check, not assumed.
→ **And where the space COULD carry one, zero rank-2 roots is an ACTION, not
  just a record.** This is the largest single source of error measured in this
  project. A reference state with real doubly-excited character, returned by us
  as a rank-1 single carries an error **almost an order of magnitude larger**
  than an ordinary single. Such states are a small minority of everything scored
  and carry a large fraction of all absolute error, and they make up much of the
  extreme tail. Computing the double instead brings the same class back into the
  ordinary range, and closing it is the largest single MAE lever measured here.
  [evidence: EVIDENCE.md#doubles-dominate-the-error]

  So a window with no rank-2 root, in a space that structurally admits one, is a
  *predicted large error* on whatever states that window did return — not a
  clean negative. Treat it as rule E's own trigger: grow or re-place the space
  so a double can form, and re-run, before the states are believed. The
  chemistry is concentrated and recognisable from the chromophore: cyclic
  conjugated ketones and thiones, and transition-metal diatomics, dominated the
  failures.

  **What does NOT work as the trigger, measured:** our own rank census as an
  error predictor. Roots we compute *as* rank 2 are not the bad ones — in one
  arm they scored *better* than singles. The signal is the **absence** of a
  double where one belongs, never the presence of one. Nor does the PT2 gate
  reach this class — it catches only a small fraction of the extreme residuals.
  Both are worth running; neither is this check.
→ **Can the space carry a double at all?** A double needs a donor it can
  doubly vacate and an acceptor it can doubly occupy, both active. Check
  that explicitly against the realised space (readback 3) before concluding
  a molecule has no double: a space that structurally excludes one will
  report zero rank-2 roots on every window you try, and that is a statement
  about the space, not the molecule.
→ **Verification gate, mirroring rule G's**: a run only produced a double if
  some root's *dominant* configuration differs from the ground by two
  occupations. A root whose weight is spread thin with nothing clearly ahead
  cannot be classified by rank at all — that is a poorly defined active
  space, and it is fixed before the state is claimed, not after.

Two limits, stated so this doesn't become a mandate to manufacture doubles.
The census **reports**; it does not require that every molecule yield a
rank-2 state, and most will not. And it is not licence to widen `nroots`
indefinitely hunting one — the existing stopping signal above still binds at
two failed increases. What changes is only that the *absence* of a double is
now measured and written down rather than never looked for.

Note a **narrower window is not a subset of a wider one** — root ordering
reshuffles with the average rather than truncating, so narrowing for
accuracy can lose a state outright.

**Bound the state-average, and SPLIT rather than widen past the bound.**
Followed mechanically this sub-check drives molecules to 13-18 roots, and a
wide state-average isn't free — the orbitals compromise across every state
in it; the same states computed under narrow vs wide windows favor narrow
more often than not (a few hundredths of an eV, median, but consistent, and
free). Two things look like "more roots," only one is harmful: averaging
over *near-degenerate* states is required (truncating a multiplet mid-way
biases every state in it — a dense d/f-manifold must be averaged whole);
averaging over *well-separated* states dilutes. The question is never "how
many is too many" but **"are these states degenerate with each other?"** —
keep a degenerate group together at any size, never pool well-separated
groups.

**Get the bound from `literature.csv`, not a constant** — the right number is a
system property (an organic's count is wrong for a metal by a large factor).
`propose()` prints `nroots_per_mult` for candidate rows; read it for
`grounded_in` entries and comparable systems, and let their range set the
ceiling. Recompute rather than trust a remembered figure — the database grows
and numbers go stale silently. `python code/literature_check.py` recomputes the
per-class distribution and the degenerate-irrep convention against what this
file claims and exits non-zero on drift. It is a report, not a gate — **the rule
is about degeneracy, not a count.**
[evidence: EVIDENCE.md#nroots-bound-figures]

→ Past the bound, the answer is **another calculation**, not a wider one:
  run a second job covering the higher states (its own active space if
  needed), take each state from the narrowest window containing it. The one
  exception: never split a degenerate manifold across two jobs — keep it
  whole, split only between manifolds.

**A molecule is not the unit of work, and this is the DEFAULT SHAPE, not an
escalation.** The ladder assumes one molecule -> one space -> one state-average
-> converged, and `state.json` encodes that. Read literally it produces one wide
calculation per molecule, which is the wrong shape: measured against a protocol
that reproduces its own published values, a wide-single-calculation arm covers
far fewer states, and within that protocol the *narrower* calculations reproduce
better than the wider ones. Several small CI problems also cost less than one
covering everything.

→ **Decide the SET of calculations at sizing time, not the calculation.** Before
  attempt 0, group the states you are after and expect the answer to be more
  than one job for most molecules. Two states belong in the same calculation
  when they are **near-degenerate** (a degenerate term's components, a d/f
  manifold — truncating one biases every member, so these must be averaged
  whole) or when they are **built from the same orbitals**. Otherwise they
  belong in separate ones: a valence n->pi\* and a diffuse state are not served
  by one orbital set, and averaging them together compromises the orbitals for
  both.
→ **Take each state from the narrowest window that holds it.** Widening an
  existing window to reach one more state is the move to distrust; adding a
  calculation is usually the better one.
→ The one thing never split: a degenerate manifold. Split **between** manifolds,
  never through one.

Nothing here licenses copying another study's job layout — the grouping follows
from which states share orbitals, which is visible from the chemistry and from a
first converged run, and it has to be derived per molecule like everything else.
[evidence: EVIDENCE.md#narrow-calculations-beat-wide]

**Splitting needs a trigger, or it never happens.** The bound above comes from
`literature.csv`, which is exactly what is missing where sizing is hardest — so
as written this rule is unreachable in the case that needs it, and an arm run
without it split **nothing** — one calculation per molecule throughout, where an
arm that did split averaged well over one. Use a trigger that needs no reference: **when rule G's MCRPA
probe shows the low manifold mixing valence and Rydberg acceptors, split into a
valence calculation and a Rydberg one** rather than growing one space to span
both. That is the concrete form of this paragraph, it is decided from a probe
this policy already runs on every molecule, and Rydberg states were a large
share of the misses measured. [evidence: EVIDENCE.md#coverage-failure-modes]


**F. Converged, but state ordering or relative energies disagree
sharply with `literature.csv`** (see cross-check below)
→ Don't silently accept. Flag `needs_review` with the specific
  discrepancy noted — this needs a human chemist's judgment, not another
  automatic resubmission.

**An NEVPT2 residual is not purely a statement about the active space.** The
PT2 correction is itself basis-sensitive in a way the underlying wavefunction is
not — it degrades as the basis shrinks even where the wavefunction stays
qualitatively well described. So where a comparison crosses basis sets — against
a reference computed in a different one, or after any basis change of our own —
some of the residual belongs to the basis, and attributing all of it to the
space is wrong. This project's arms run aug-cc-pVTZ to match the reference set,
which is why this usually does not bite; it bites the moment that stops being
true. [evidence: EVIDENCE.md#nevpt2-basis-sensitivity]

**G. Rydberg states — the ladder cannot reach them by expanding, and has to
be told to go get them.**

Rules A–F are structurally incapable of producing a Rydberg state — not
occasionally, but never (a reference set of low-lying states can easily be a
substantially Rydberg). They are outside the window and invisible to every test
here: a converged valence window `lo–hi` typically has the lowest diffuse
orbital sitting at `hi+1` — the valence space stops just where the Rydberg
manifold starts, so the ladder falls one orbital short by construction.

**NO AUTOMATED ACTIVE-SPACE SELECTOR FIXES THIS, so this rule can never be
outsourced to one.** Every such scheme — orbital entropies from DMRG, and the
cheap approximations to them — ranks orbitals by how much *static correlation*
they carry, and a Rydberg acceptor carries almost none (NOON ~ 0 until a state
occupying it enters the average, the same reason rule E's virtual-side test
cannot discover one). An importance ranking therefore puts the orbital this rule
exists to find at the **bottom** of its list, and used as a check would argue
for evicting it. [evidence: EVIDENCE.md#no-selector-finds-rydberg]

Two consequences. Any importance-based ranking adopted here must **skip
`state.diffuse_active_orbitals`**, exactly as rule D's element/shell/atom checks
do — otherwise it condemns every correct rule-G space in the set. And the MCRPA
probe below is not a stopgap awaiting a better selector: it asks which orbital a
*particular excited state* needs, which is not what any selector does.

**But do not assume the diffuse manifold begins above the valence
virtuals.** In an augmented basis it often begins *at the LUMO*, interleaved
among or below the valence virtuals — a usual-size frontier window then
holds diffuse orbitals and **no valence virtual at all**, so the ordinary
valence excitation is what fails to form, and a whole block arrives far too
high on a space that looks correctly sized. **The two cases separate at no
cost — read the ground CI weight first**: a window full of diffuse orbitals
has nothing to correlate (CI weight ≈ 1.00, readback 2); a valence window
that merely stops short correlates normally and is just missing the
acceptor. They need opposite corrections, since the two guess orderings
fail in opposite directions: **occupation-ordered** (correlated natural
orbitals) pushes a Rydberg acceptor to the bottom of the virtual list
(near-zero ground occupation) — the window holds valence virtuals, no
acceptor. **Energy-ordered** (SCF) in an augmented basis pulls the diffuse
manifold up to the frontier — the window holds acceptors, no valence
virtual. Score the window's virtuals for diffuseness and count each kind; a
window with zero of either is the diagnosis.

Treat `hi+1` as the place to check first, never a boundary to assume — the
MCRPA probe below locates the manifold; a fixed offset is not a substitute.
This is why the action **extends** `norb` to swallow the acceptors rather
than re-placing the window: they're added *to* a valence space, not
substituted for its virtuals. Where diffuse orbitals sit between the valence
occupied and virtual, no contiguous window holds both and the space must be
built by naming orbitals. [evidence: EVIDENCE.md#diffuse-manifold-position]

**Three rules conspire, so three have to give:** E cannot discover a Rydberg
orbital (its virtual-side test looks for appreciable occupation; NOON ≈ 0
until a state occupying it enters the average, so the one test that could
pull it in can't see it). D evicts one if it arrives (delocalised, wrong
shell character — correctly, for every other purpose). Orbitals and roots
must move together — a diffuse orbital added while `nroots` still covers
only valence states stays empty and gets rotated back out; roots added
without the orbital just return higher valence states. Neither works alone,
so this is an explicit exception to one-change-at-a-time (same footing as
the buildup-stage exception above) — record it as a protocol stage.

**Finding the diffuse orbitals needs no reference data, but does need
MCRPA** — the **reduced** Löwdin table aggregates over principal quantum
number (manual **5.1.1.1**: a reduced population is summed per
angular-momentum type over every shell of that type), so a diffuse 3s is
indistinguishable from a valence 2s there. That qualification matters,
because the **unreduced** per-MO table does resolve it — see the lead below
before treating the reduced table's blindness as ORCA's. MCRPA (manual 5.8,
CASSCF linear response) reaches Rydberg states through its
inactive→virtual/active→virtual excitation-vector blocks and names the
acceptor MO of each state directly (`A 5 ( 18) -> V 0 ( 19)`). Run it from
the converged `.gbw` with `nroots 1` in `%casscf` and a generous `%mcrpa
NRoots`; states with CI weight ≈ 0 carried by an A/I→V pair are the Rydberg
ones, in energy order. **Run the probe on every molecule** — whether a
molecule has low-lying Rydberg states must come *out* of the probe, never
go into it, or the rule becomes circular (a lookup on molecules already
known to need them, not a procedure). One with none returns none — correct,
and costs one cheap job.

**Use MCRPA to identify, never to answer** — its own excitation energies run
systematically ~+0.5 eV high (no dynamic correlation), so put the identified
orbitals into the active space and run ordinary SA-CASSCF + NEVPT2 instead.
Two checked limits: MCRPA from a singlet reference returns **singlets
only** (no ordering for a triplet block), and it **reports no irreps**
(`%mcrpa` has no symmetry keyword; rerunning under symmetry gave
byte-identical unlabelled output, two of three test molecules aborting
outright) — an irrep for a state or acceptor must come from elsewhere.

**Three ways the probe misleads.**

- **Complex RPA roots on open-shell references.** Full RPA aborts with `found
  complex root pair(s). Not handled yet!`, usually after `Metric became linearly
  dependent by N vectors`. **`TDA true` (manual 5.8) is the documented fix.** Do
  NOT conclude open-shell is unsupported — manual 5.8 says MCRPA is *"primarily
  for open-shell and strongly correlated systems"*. This rule takes no energies
  from MCRPA, so setting TDA unnecessarily costs nothing; use it by default on
  open-shell probes.
- **Unnormalisable eigenvectors.** A printed contribution is a *squared*
  coefficient and **cannot exceed 1**; a pathological run breaches that by orders
  of magnitude. **Check the largest weight in the whole run before reading any
  state** — an individual state can look entirely reasonable while the same run
  carries an impossible weight elsewhere.
- **Spurious null roots.** Some runs open with states at `E = 0.000000` carrying
  unnormalisable coefficients. Discard them **by energy, never by position** —
  the count varies between runs, so "skip the first two" throws away real states
  more often than not.

**Scan every state, not the first few.** A molecule's low states can all be
inactive→active (valence) with the Rydberg signature not appearing until
several states further up; stopping early returns "no low-lying acceptor" when
that is false. The signature also has two shapes — several donors into one
virtual, and one donor spread over several — so keying on either alone misses
half. [evidence: EVIDENCE.md#diffuse-manifold-position]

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
`.gbw`. Manual 5.8.3: NTOs are invariant to any unitary transformation of the MO
sections, so they survive the orbital-basis mismatch between an MCRPA run
(CASSCF orbitals) and a symmetry probe (HF orbitals). Convert with `orca_2mkl
<basename> -molden` and score by **smallest Gaussian exponent per (atom, angular
momentum)** — the augmenting function of an aug- basis is the lowest-exponent
one, listed explicitly in the molden file. The two classes separate by an order
of magnitude: valence n→π\* carries well under 0.1 diffuse weight, Rydberg
0.8–1.0; anything between is a genuinely mixed state, not a borderline metric
call. **Do not score by basis-function INDEX instead** — in an augmented basis
the virtual space is largely *spanned* by diffuse functions, so index-weight
over-reports badly. Exponent is the physical quantity; index is bookkeeping.
Treat the result as a spectrum: a threshold will mislabel genuinely mixed states
wherever it is put.

**An untested route, deliberately not adopted.** The unreduced Löwdin table
(`Print[P_OrbPopMO_L]`, manual **5.1.2.1**, also printed by `! LargePrint`)
resolves the shell the reduced table hides, so it looks like a free replacement
for the exponent score — but scored both ways on the same run the two disagree
materially per MO, and which is wrong has not been established. **MCRPA plus the
exponent score remain rule G's method.** Anyone adopting the unreduced route
owes it the sensitivity check every derived classifier here owes, before a
single verdict is quoted.
[evidence: EVIDENCE.md#diffuse-manifold-position]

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

Expect the two symmetry cases to behave differently. A **totally symmetric**
acceptor (`3dz2`, `3s`) mixes freely with the many diffuse s orbitals of its own
irrep and comes back smeared across several roots; a **non-totally-symmetric**
one (`3dxy`, `3dx2-y2`) is often the only diffuse orbital of its symmetry and
comes back essentially pure. **A smeared acceptor is a reason to doubt an
identification, not a licence to take the best-matching energy.**
[evidence: EVIDENCE.md#angular-momentum-match]

→ **Action**: extend `norb` to swallow the identified acceptors (often, but
  NOT reliably, contiguous just above the window — see the angular-momentum
  note above), or `rotate` a specific MO in if one
  lies high in the virtual manifold; raise `nroots` to reach the highest
  Rydberg state in MCRPA's ordering; restart from the converged `.gbw`. Two
  thresholds:

  | quantity | value | why |
  | --- | --- | --- |
  | orbitals added | **≥ 5** | success rate rises monotonically with count and only becomes reliable around five; one or two essentially never populate a Rydberg state |
  | extra roots, non-ground block | **+3** | MCRPA orders singlets only; a triplet block held at the singlet count returns no Rydberg states at all |

  No third threshold on CI dimension — that's a cost (walltime/cores/
  `%maxcore`), not a verdict on whether the space is right; size it (see
  "Size resources by CI DIMENSION") and ask the scheduler accordingly. The
  orbital count is a threshold, not a minimum, because the acceptor isn't
  known individually in advance — a state's acceptor may be any of several
  nearby virtuals, and adding a subset leaves it unable to form; the whole
  neighbourhood is what's reliable. **Never trade the orbital count away for
  cost** — the ≥5 threshold is a chemistry finding (below it the state
  doesn't form, not "forms worse"); raise resources instead, and record
  "reduced coverage" only when unaffordable at the cluster's own limits,
  stating dimension, resources tried, and the limit hit. If recalibrating the
  threshold, count only blocks that *have* Rydberg states to find.
  [evidence: EVIDENCE.md#diffuse-manifold-position]

→ **Declare the diffuse orbitals so D leaves them alone.** Set
  `diffuse_active_orbitals` in `state.json` to the deliberately-placed MO
  indices; D's element/shell/atom checks skip exactly those and police
  everything else normally. Unset changes nothing (empty means "none
  claimed," not "don't check"). E's `INERT_AFTER_EXPANSION_NOON` revert must
  skip them too — a declared diffuse orbital at NOON ≈ 0 is the expected
  outcome, not a passenger.

**WHERE A RECIPE ALREADY EXISTS, THIS WHOLE RULE IS THE WRONG TOOL.** Rule G is
for *discovering* a Rydberg state when nothing tells you it is there or which
orbital carries it. When a source states the space and the state-average that
produced the state — a benchmark table being reproduced, a cited protocol — the
state IS reachable at that size, and the job is to realise it, not to enlarge
it. Extending `norb` there answers a different question and quietly produces a
number from a different calculation.

The construction such sources typically use is much cheaper than this rule:
successive Rydberg states along one symmetry are reached by adding **one orbital
of that irrep and one root** per state, so the target is the *highest* root of
its block and the state-average covers every lower state of that symmetry. It
needs the target's symmetry and its position in the series — which discovery
does not have, and which is exactly why this rule exists for the unknown case.
**Take the sizes from the source being reproduced, never from here.**

So when a run of a *stated* space fails to contain the state, the defect is
which orbitals fill the window, and the tools are rule D's (guess ordering,
within-irrep rotation, natural orbitals under symmetry), not this rule's.

**A tailored space may be simpler than all of this.** The machinery above
(MCRPA identification, multi-acceptor unions, a minimum count) exists to
make ONE wide space serve valence and Rydberg states together. A dedicated
calculation need not: a space one orbital larger than the valence one,
averaged over 2-3 roots, can carry the lowest Rydberg states alone. If the
molecule's states run as separate calculations (rule E's split), the
Rydberg action collapses to that, and most of this rule is unnecessary — the
identification step is still needed (a published space may simply name the
diffuse orbital, but a derived space has to find it), fed into the smallest
space that holds the target states, for chemical reasons (narrower gives
better excitation energies) not cost.

**Verify by character before believing any of it.** A run only produced a
Rydberg state if some state's dominant CI configuration actually occupies
one of the added orbitals — expect it to catch a large share of runs that
converge cleanly under this rule and produce nothing anyway (too few
orbitals added). A run failing this gate is `NOT_COMPUTED`, never matched by
energy order. **The gate needs both halves**: occupying a newly added
orbital is necessary but not sufficient (an extended window can pick up an
ordinary valence orbital purely because the range grew — check the added
orbital's own composition, the exponent test above, before accepting the
match; occupying an added slot and being diffuse are separate facts, both
required). When deciding whether a position falls in the *original* window
or the *added* one, count from the original window's actual printed
boundary, not an assumed offset — easy to get backwards under an extension
that changed the window's size.


**H. None of the above — converged, orbitals sensible, occupations clean,
literature-consistent**
→ `status = converged`. Done.

**Three things must be on record before H may fire.** The first two are not
detectable by anything in H's own list — H signs off on the states you *have*,
and both of these are about states you may not have. Rule G's MCRPA probe
(run on every molecule, however it came out) and rule E's **rank census** (the
window's single/double distribution, and if zero rank-2 roots, whether the
space could carry one at all). Both are cheap, both can return "nothing here"
as a valid and useful answer, and a molecule closed without them is closed on
the absence of evidence rather than on evidence of absence.

**The third is the PT2-vs-CASSCF reliability gate, and it needs no reference
data.** For each scored state compare the excitation energy at the two levels:
where `|dE(NEVPT2) − dE(CASSCF)| >= 1.1 eV`, the result is unreliable and H
must not fire on it. Both numbers are already parsed and kept separate
(`state_energies` vs `nevpt2_state_energies`), so this costs nothing and is
computable on every finished run.

**A tripped gate must name an ACTION, or it deadlocks the ladder.** A run that
converged cleanly matches none of A–D, so "H may not fire" alone would leave
the molecule cycling with nothing to do. What a large PT2-vs-CASSCF gap says is
that the zeroth-order description is inadequate *for that state* — the
reference wavefunction is doing too little of the work and PT2 too much. So the
action is rule E's, aimed at the flagged state: check first whether it is
**mis-identified** (readback 2's configuration check, and the identification
routes above —
cheaper, and a mis-paired state can manufacture an arbitrary gap), then treat
it as a **sizing** problem — the flagged state's donor or acceptor is missing
or under-described. Record the gap in `verdict.md` with the state it belongs
to, since it is per-state, not per-molecule: one bad state does not condemn the
other roots in the same window.

It is a genuine addition rather than a restatement: the four readbacks check
the total energy, the CI weight, the realised space and index locality, and
none of them sees a state whose two levels of theory disagree wildly.
The gate is Bao & Truhlar's step-3 test, quantified independently by King &
Gagliardi and **measured here before adoption** on this project's own scored
states, where flagged states carried materially more error than the rest. A
threshold scan across a wide range keeps the separation in the same direction at
every cut, so the effect is not an artefact of where 1.1 eV sits.
[evidence: EVIDENCE.md#pt2-casscf-reliability-gate]

**It is a LADDER TRIGGER, never a scoring filter.** Dropping flagged states
from a reported aggregate would lower this project's headline MAE while
improving no chemistry, and a number removed because it
looked bad is exactly the fitting-to-answers this file forbids elsewhere.
Flagging says "try another fix", not "delete the evidence".

**Two plausible-looking quality proxies are MEASURED NULL — do not build
them.** The same comparison found **no significant correlation** with
excitation-energy error for the CASSCF-to-CASCI energy drop `E_CASSCF − E_CASCI`
or for the number of **macro-iterations** the orbital optimiser took. Both look
like they should work and neither does. (This says nothing about the
macro-count's *other* uses here: detecting a doomed or stalled job is a
scheduling judgement about wall-clock, not a claim about accuracy.) A third
estimator in that comparison is one this file already runs — rule D's AVAS
space-survival SVD — and it is real but weak, useful as calibration for a check
already in place, not a substitute for the PT2 gate.
[evidence: EVIDENCE.md#pt2-casscf-reliability-gate]

**Stopping: `attempt >= max_attempts` (default 8), and nothing else.**

That is the whole rule. There is no early give-up condition — no "same
diagnosis N times", no "this looks structurally impossible", no citing
another molecule's exhausted budget to shortcut your own. Until the counter
reaches the cap, the answer to a failed attempt is always **another attempt
with a different fix**.

- **A repeated diagnosis is not a reason to stop. It is a reason to change
  the fix.** Recurrence tells you the previous *action* was wrong, which is
  information about the action, not about the molecule.
- **Every attempt must try something genuinely different**, and the
  verdict names what. Repeating a fix and calling it a new attempt spends
  the budget without buying anything.
- **Count the actions available, not the diagnoses seen.** A single
  diagnosis usually has many distinct actions under it — for rule D alone:
  within-irrep rotation, each guess ordering (energy-ordered SCF orbitals,
  correlated natural orbitals, and the density variants of those), AVAS,
  staged `MOREAD` buildup, localization, and the state-average weights. So
  "rule D failed" is never a category that can be exhausted in two or three
  attempts.
- **A structural-impossibility argument does not end the loop.** It is a
  claim, and it survives only until someone names an untried lever. A fix
  you have not thought of is indistinguishable, from the inside, from one
  that does not exist — which is exactly what the budget is for. It buys
  attempts against your own blind spots, not against the chemistry's.
- **Infrastructure failures are not attempts.** A job killed by the
  scheduler, a missing `moinp` file, a malformed input, a corrupt or
  unparseable output: fix it and resubmit without incrementing the count.
  These say the *run* was never performed, not that the chemistry failed.
- **When the budget genuinely runs out**, set `status = needs_review` and
  write a verdict that shows `attempt == max_attempts` and lists each
  distinct action tried and what it returned. That is a finding. A verdict
  that stops earlier is not, and has no rule to point at.

**Reading energies across attempts, for choosing the next fix — not for
stopping.** Compare only across attempts with an unchanged setup: same
`nel`, same `norb`, *and* same `nroots`. A resize restarts from a fresh
guess and a larger space is essentially always lower by the variational
principle regardless of solution quality; widening `nroots` changes what the
orbitals compromise across, so the ground state's own energy can drift
upward benignly. Comparing across either kind of change makes a healthy
rule-E sequence look like divergence. Only converged attempts carry
comparable energies at all — a non-converged CASSCF's numbers can be a
partial read from an iteration that never settled.

**But STRUCTURE converges long before the energy does, and that asymmetry is
usable.** The sentence above is about *energies*; it does not mean nothing in an
unconverged run can be trusted. Composition, occupations and the realised
per-irrep counts are qualitative facts that settle early — "only about two
decimals" — while the energy is still moving in its last ones. Stein & Reiher
rely on exactly this for active-space selection: "a qualitatively correct, but
energy-wise not fully converged" wavefunction serves
(J. Comput. Chem. 2019, 40, 2216).

Practical consequence: a mid-run `.out` can answer "is this the space I asked
for, built from the atoms I declared" before the job finishes — readbacks 3
and rule D's composition check do not need the converged banner, and the
`Determined orbital ranges` block and `N(occ)` line print every macro. That is
worth using when deciding whether to let a long job continue or kill and
resubmit. It does **not** extend to readback 1, the energy gate, which is the
one thing that genuinely needs convergence.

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
- `manual/orca/` — ORCA keyword syntax (see `ORCA-KEYWORDS.md`).

A third route, **chemical intuition, may ground a decision at any point in a
run, and may overrule the escalation ladder and the literature cross-check when
the chemistry in front of you says they are wrong.** The ladder is guidance and
`literature.csv` is precedent from *similar* systems; neither is evidence about
*this* molecule. Where the output in hand contradicts them — an orbital whose
composition says the ladder's next action is pointless, a state whose character
says the analogous entry described something else — follow the chemistry. A rule
applied against the evidence is not rigour; it is this file's opening failure
wearing a rulebook.

What that permission costs, every time it is used:

- **Say plainly that you are overruling, and what.** Name the rule or the
  cited entry, say what it would have done, and say what the output showed
  that makes it wrong here. "Rule E would expand the space; the boundary
  NOON is 1.999 because that orbital is an inert σ spectator, so expanding
  buys CI cost and nothing else."
- **Ground it in something readable.** Composition, occupations, CI
  configurations, symmetry, electron counting — a chemical argument another
  chemist can check against the same output. Not a preference, not a
  remembered number, and never a value fitted to reproduce an expected
  answer.
- **Mark it as intuition, never as precedent.** `grounding_type:
  chemical_intuition`, `grounded_in` stays `[]`, the reasoning goes in
  `verdict.md` at the same rigour a citation summary would get, and the flag
  propagates to any results export so a reader can separate
  citation-grounded from judgement-grounded results. An intuition dressed up
  as a citation is fabrication.
- **It does not license guessing ORCA syntax.** Keywords still come from the
  manual, cited by section. Intuition decides *what* to do; the manual is
  still the only source for *how to write it*.

Chemical intuition is also the documented route for initial active-space
sizing when nothing in `literature.csv` is genuinely analogous — see
`SIDECAR.md`, which additionally requires stating the intent as
target orbitals and letting the count follow, so the claim stays auditable.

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
are requested. Sizing on root count instead has cost multiple job-cycles, and
the mistake is easy to make because `nroots` is the number you were just
editing. The dimension also moves fast with `norb` — dropping three orbitals can
be four orders of magnitude — which is worth knowing when a space is genuinely
oversized, but is **not** a licence to trim one the chemistry requires. A
`%maxcore` inherited unchanged from a small valence job is a common cause of
"Not enough memory for NEVPT2". [evidence: EVIDENCE.md#ci-dimension]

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

You are not limited to the keywords already in the template. **Read
`ORCA-KEYWORDS.md` before using any option the template has no field for, and
before building any mechanism of your own** — ORCA has probably already built
it. Two standing rules from that file bind every such use: **verify the syntax
in `manual/orca/text/` first, never guess** (if it is not in those chapters it
is a `needs_review`, not a guess), and **cite the section** in the `verdict.md`
reasoning, e.g. `shiftup 2.0 (manual 3.13.3.1)`.

`ORCA-KEYWORDS.md` also carries the chapter provenance and grep recipes, the
fact that **NBO and NPA are unavailable on this cluster** (a run requesting them
silently produces nothing rather than failing), two aborts with documented
remedies (redundant auxiliary basis; the NEVPT2 `ReIndex failed to read I_AV`
transformation abort), and the rule that a limitation you infer from the options
you happen to know about is a hypothesis, not a finding.

Three injection points, all in `state.json` — the ladder renders through these:

- `extra_convergence_keywords` — simple-input keywords appended to the `!`
  line (not just convergence ones, despite the name).
- `extra_casscf_lines` — list of lines rendered verbatim inside the
  `%casscf` block, e.g. `["shiftup 2.0", "trafostep RI"]`.
- `extra_input_blocks` — list of whole `%block ... end` strings rendered
  verbatim before `%casscf`, e.g. `["%method\n   FrozenCore FC_NONE\nend"]`.

All three persist across attempts (unlike one-shot `rotate_pairs`) — clear them
in `state.json` when no longer wanted. The ladder still governs *when* to act
and one-change-at-a-time still applies.


## Symmetry: `! UseSym`

**Opt-in, not the default.** `irreps` unset reproduces symmetry-free
behaviour. Switching it on forces every block to name an irrep — a wrong
choice is silent and severe, since those states are then never computed at
all, not merely mislabelled.

**Not combinable with AVAS** (ORCA refuses outright) — AVAS is how a space
whose per-irrep distribution differs from the frontier gets built, so
symmetry means giving that up. **Not for open-shell d/f systems** — the
convention there is the complete manifold (rule E); D2h is abelian and can't
carry a degenerate irrep, so completeness avoids the reassembly problem
rather than managing it. Use symmetry deliberately, per calculation, when
something names the irreps — a source recording state-averaging by irrep,
or a probe run (`code/sym_probe.py`) that has labelled the orbitals.

### What it buys

**State selection**: without it, `nroots 3` returns the three lowest roots
of that multiplicity, whichever they are — a reference specifying states by
irrep can't be matched that way, and requesting the same NUMBER of states
isn't requesting the same states. **Several irreps can share one job**
(verified, though the manual never shows a multiplicity repeated across
irreps):
```
%casscf mult 1,1   irrep 0,1   nroots 2,2 end
  -> CAS-SCF STATES FOR BLOCK 0 MULT= 1 IRREP= A' NROOTS= 2
     CAS-SCF STATES FOR BLOCK 1 MULT= 1 IRREP= A" NROOTS= 2
```
so "a few roots in every irrep" is available in one calculation — usable
without knowing the target irreps in advance. It also prints an `Irrep`
column beside every orbital and per-irrep active-space counts (`Irrep A'
... #(active)=3`), so a published breakdown can be checked against what
actually ran.

### Costs and traps

**It rewrites the geometry, which is a CONTROL.** ORCA reorients, centres,
*and idealises* the structure. Reorientation/centring are harmless (energy
is invariant); idealisation isn't, since the geometry is normally held fixed
across a sweep so a residual measures the active space.

**DO NOT use `CleanUpCoords False` to protect it — on this ORCA 6.1 install
that keyword silently corrupts the SCF by several hartree.** ORCA builds the
symmetry-adapted orbitals in its canonical frame; the keyword suppresses the
coordinate update, so the SALCs no longer match the coordinates the integrals
use and energies come back **below** the true minimum — with clean banners,
plausible excitation energies and correct per-irrep counts. Only the
total-energy gate catches it. `! UseSym` on its own is sound. Manual 2.19.6 does
**not** document this, so treat it as measured behaviour of the installed build
and re-check after an ORCA upgrade.
[evidence: EVIDENCE.md#cleanupcoords-corruption]

**Protect the geometry by reading it back instead**, which measures what the
keyword only promised. ORCA's `SYMMETRY HANDLING SETUP` block prints

    Root mean square distance .... 0.000000000000000 au
    Maximum distance          .... 0.000000000000000 au

Near-zero means the clean-up was a pure rotation and translation — energy
invariant, control intact. Anything appreciable means atoms actually moved,
and that molecule needs an explicit `PointGroup`/`SymThresh` decision before
its energy is believed. Structures already optimised under symmetry (as
benchmark geometries usually are) come back exactly zero.

**Only D2h and its subgroups** are supported; anything higher is silently
reduced, and a genuinely degenerate manifold (T2g in Oh, an E level)
appears as SEVERAL subgroup irreps — a per-irrep root count is no longer a
per-manifold one. Check the reduced group ORCA reports.

**Detection is threshold-dependent and fails quietly.** `SymThresh`
defaults to 1e-4 Bohr; ordinary optimisation noise can drop the detected
group below the true one. Check the reported point group against
expectation; raise `%Sym SymThresh 1.0e-2 End` if too low, not far (too
large and distinct distances read as equal). `PointGroup "..."` skips
detection and imposes a group, orientation your responsibility; `l <= 8` is
enforced while symmetry is in use.

**The axis convention is documented** (2.19.4): the unique highest-order
axis becomes **z**; for **C_nv (n≥2)** a vertical mirror plane becomes
**xz**; for **Cs** the mirror plane becomes **xy**. So a planar C2v molecule
has its plane rotated into xz (π = **py**), while D3h's unique C3 axis is
perpendicular to the plane (π = **pz**).

`SymRelaxSCF` (default False, 2.19.6) freezes per-irrep occupation numbers
during SCF — consistent with the guess being the only lever on per-irrep
distribution, but untested here and not a direct active-space control.

**An `irrep` index is a per-point-group convention, not portable.** A wrong
index computes a real, cleanly converged state at a plausible energy — just
not the intended one. Confirm the index-to-label mapping against ORCA's own
`IRREP=` line before trusting a remembered index; set the acceptance
condition on the reported label, not the index.

**Size each irrep's `nroots` against how many target states share that
irrep**, not the multiplicity's total — a one-root block can't produce two
states of that irrep, and energy-order pairing hides the shortfall
completely. **A per-irrep root count doesn't say which multiplicity owns
which root** — "one root in irrep X, one in Y" across multiple
multiplicities is consistent with several assignments; resolve against a
state pinned down some other way (independent citation, or identification
by character) before letting a reading become a convention.
[evidence: EVIDENCE.md#irrep-multiplicity-ambiguity]

**Dropping symmetry to repair a space is not license to widen the root
count "to be safe."** Symmetry's job is state *selection*; losing it
doesn't create a gap more roots can fill. Its replacement is identification
by character (CI configuration, transition-dipole polarisation) — extra
roots just dilute the state-average across states never wanted.

### Deriving `nel` when a reference gives orbitals but not electrons

**Interleave around EACH IRREP'S OWN frontier, occupied first.** Take the
irrep's occupied orbitals downward from its HOMO and virtuals upward from
its LUMO, alternating (HOMO, LUMO, HOMO-1, LUMO+1, ...) until the irrep's
*n* orbitals are filled; `nel` is the summed occupation taken (2 per
doubly-occupied, 1 per singly). For a closed-shell reference this collapses
to `nel = 2 * SUM_i ceil(n_i / 2)` over the per-irrep counts listed.
**Classify "occupied" by occupation > 0, not `occ > 1.0`** — the difference
is exactly a SOMO, which the strict form drops into the virtual list,
corrupting the occupied stack and electron count for every irrep holding
the open shell. [evidence: EVIDENCE.md#somo-boundary]

**It is NOT "the n orbitals closest to the HOMO-LUMO midpoint by energy"** —
virtuals cluster tightly above LUMO while occupieds spread far below, so
ranking by |E−midpoint| systematically over-selects virtuals and can return
**zero** occupied orbitals in an irrep that should contribute a pair. The
failure always under-counts electrons, so a suspiciously small `nel` is the
symptom. **Subtract any diffuse orbital from the irrep's count BEFORE
interleaving** — unoccupied in the ground state, but occupied-first
interleaving hands it a slot anyway, overcounting by exactly 2 electrons per
diffuse orbital. Its irrep follows from the state label:
`Gamma_acceptor = Gamma_state (x) Gamma_donor`, and a 3s acceptor is
totally symmetric by definition. (The derivation assumes the window is the
frontier set in each irrep — broken by a space deliberately reaching down
to a lower sigma orbital or up to a diffuse acceptor.)

**Where a supplied `nel` and the derivation disagree, trust the derivation
— and check the sibling.** Two calculations specifying the *same* space
disagreeing on electron count is the shape of a transcription fault: the
wrong value shifts the window by an orbital or two while per-irrep counts
still read correctly (**a count can match while the orbitals differ**), so
readback 3 passes and the energy doesn't. Where the mis-count forces a
diffuse acceptor doubly occupied, the requested state can't form at all —
errors of several eV collapsing to zero on a single integer.

### Printing

**`NormalPrint` truncates the orbital listing** (as little as a third,
method-dependent). Use **`! LargePrint`** whenever per-irrep frontier
structure matters — the MO count then equals the basis dimension, the check
that it's complete. **`! LargePrint` DOES print the Löwdin populations rule
D reads**, both the reduced `LOEWDIN REDUCED ORBITAL POPULATIONS PER MO` and
the unreduced `LOEWDIN ORBITAL POPULATIONS PER MO`, with no `%Output` block
needed. This file previously claimed the opposite, which would have made a
labelling probe look impossible whenever the print flag was forgotten.
[evidence: EVIDENCE.md#largeprint-loewdin]

The per-MO decomposition is a documented population-analysis print, not a
CASSCF one: `Print[P_ReducedOrbPopMO_L]` in `%output` (manual **5.1.2.1**),
or the simple-input keyword **`! ReducedPop`**, "prints reduced orbital
populations per MO" (manual **5.1.12**, Table 5.1; `! AllPop` / `! NoPop`
switch every analysis on or off). Setting the flag explicitly is still
harmless and worth doing when the probe is not already `LargePrint`:
```
! moread noiter
%Output Print[P_ReducedOrbPopMO_L] 1 End
```
`noiter` re-reads the converged `.gbw` with **zero** iterations, so the
probe can't move what it exists to label; the reproduced ROOT 0 energy to
eight decimals is the check that the probe *is* that calculation. Run it
per **run**, not per molecule — active-orbital position and MO index are
run-local (readback 4). Note the CASSCF module prints
`LOEWDIN REDUCED ACTIVE MOs` for the active orbitals with no flag and under
`NormalPrint`, so rule D's ordinary composition check needs no probe at all;
the probe is for labelling MOs *outside* the active space.

**Reduced vs unreduced is the distinction rule G turns on.** A "reduced orbital
population" is summed **per angular-momentum type** over every shell of that
type on the atom (manual **5.1.1.1**), which is why its rows read `0 C  s` /
`0 C  pz` with no principal quantum number, and why it cannot tell a diffuse 3s
from a valence 2s. The **unreduced** table (`Print[P_OrbPopMO_L]`, manual
5.1.2.1, also printed by `! LargePrint`) does not aggregate: its rows are
`0C 1s / 2s / 3s / 4s / 5s`, `0C 1pz / 2pz / …`, one per contracted shell, in
the order the shells appear in `BASIS SET IN INPUT FORMAT` in the same output.
See rule G for what that does and does not buy.

**Open-shell SCF under `! UseSym`: run the reproducibility check, don't
assume it fails.** Change nothing but a verbosity keyword, confirm the
**converged** energy reproduces — read `FINAL SINGLE POINT ENERGY` or the
last match, never the first `Total Energy :` (a per-iteration print that
differs between verbosity settings). Measured across a set of open-shell
molecules, every one reproduced its converged energy.
[evidence: EVIDENCE.md#open-shell-usesym]

### Two stopping rules

**Do not infer a missing parameter by fitting it to reference energies.**
Scanning candidate `nel` values for whichever best reproduces a published
energy is overfitting (more candidates per molecule than reference values to
constrain them); the tell is winners that aren't chemically defensible. A
parameter derived from structure beats one fitted to answers, and the
fitted version can't be checked by anyone without the answers already.
[evidence: EVIDENCE.md#fitting-to-answers]

**When every structural check has passed and a residual still stands, that
is the stopping point.** Space realised as intended, ground below HF,
healthy CI weight on the expected configuration, correct excitation rank,
identity confirmed by character — where all hold and a value still
disagrees with an independent reference, nothing in the output identifies a
remaining defect, and inventing a further change is fitting to the expected
answer one variable at a time. Applies with particular force to a pair of
calculations sharing every control and differing only in target state:
where one reproduces a reference and its sibling doesn't, the residual
isn't reachable by any lever here — record it as measured, not as an open
defect.

## Scoring a finished sweep against the benchmark

**Read `SCORING.md` in full before pairing a single computed state with a
reference, and decide the pairing rule before looking at any number.** How
states are paired dominates the reported error — the same runs score several
times worse under naive pairing than under character-aware pairing, with nothing
about the chemistry different.

**It is read only at the end of a sweep, with the key in hand** — nothing in the
ladder calls into it mid-run, and a blind arm reads "Identifying a computed
state from its own output" instead.

`SCORING.md` carries what needs the key: pairing a named state to a reference
(match by character, never energy order; refusing coarse keys), the pairing
outcomes (`NOT_COMPUTED`, the converse `DROPPED`, per-molecule coverage), and
reading the aggregate (the plausibility cut, block-splitting cost, reporting the
tail alongside the mean, and not stating a verdict from a partial sample).

## Things to never do

- Never delete a `.gbw` file that a running or future attempt might need
  as `moinp`.
- Never change `nel`/`norb`/`mult`/`nroots` and orbital rotations in the
  same attempt — isolate variables. **This applies to diagnostic and probe
  runs too, not just chemistry attempts:** infrastructure debugging deserves
  the same discipline as the ladder.
  [evidence: EVIDENCE.md#sanity-check-that-cannot-fail]
- **Never accept a calculation on a sanity check that cannot fail.** Orbital
  and electron counts are fixed by the basis and the formula, not by the
  solution, so they cannot see a collapsed SCF. Check a **total energy**
  against something already known — a converged run for the same molecule, or
  simply the sign — before trusting any derived quantity. One line, and it
  catches whole classes of silent failure, the same way "check the ground
  state comes out lowest" does when scoring.
  [evidence: EVIDENCE.md#sanity-check-that-cannot-fail]
- **Never build a measurement before checking whether ORCA already printed it,
  and never let a scorer's preference decide what is measurable.** In order,
  before constructing any probe:

  - **grep the outputs you already have for the quantity.**
    `Irrep … #(active)=` (any symmetry run), `AVAS P matrix eigen values`,
    `Determined orbital ranges`. These are exact and need no threshold.
  - **ask which runs your tooling is showing you.** If a filter picks "best" by
    one criterion, it is also deciding what evidence you see about every other
    criterion. State that coupling explicitly or remove it.
  - **a derived classifier needs a sensitivity check before its verdicts are
    quoted, not after.** If the answer moves when the cut moves across a
    plausible range, it is a threshold, not a measurement.
  - **prefer a cut RELATIVE to the same calculation over an absolute one.**
    Where a quantity's scale varies by system, a fixed number is a transferable
    threshold only by luck. Stein & Reiher's active-space selection turns on
    exactly this, scaling each orbital's entropy to the largest one in that same
    calculation. This file already reached that instinct once, for readback 2,
    and then wrote every other threshold as an absolute. Those are not wrong —
    several were calibrated here — but when one next misfires, **re-expressing
    it relative to the same run's own distribution is the first thing to try,
    ahead of widening it.** [evidence: EVIDENCE.md#relative-vs-absolute-cuts]

  [evidence: EVIDENCE.md#probe-before-grep]
- **Never treat an empty grep as an answer without confirming the search path
  exists.** A null result and a wrong path are indistinguishable in the output,
  and the wrong path is silent. Before concluding a thing is absent, `ls` the
  directory being searched; before concluding it is present, read the matched
  line in context. `grep -c` returning 0 or 1 is not a measurement until both
  are done. [evidence: EVIDENCE.md#probe-before-grep]
- **Never name a benchmark system, spec or state in this file, `SIDECAR.md`,
  `SCORING.md`, `ORCA-KEYWORDS.md` or `EVIDENCE.md`.** These are read while
  deciding, so an example drawn from a previous test — "molecule X needed a
  bigger space", "the failures were A, B and C" — hands a blind arm the answer
  for those systems and quietly converts judgment into recall. It contaminates
  every arm that reads the file, including ones that do not yet exist.

  **The same applies to measured magnitudes**, not only to names. A figure from
  a previous sweep — an MAE for some class of state, an error ratio, a hit rate,
  a count of how many states failed — is an expected answer for this benchmark,
  and a rule quoting one invites the next run to be judged against a remembered
  number instead of against its own output. That is the fitting-to-answers this
  file forbids, arriving through the policy rather than through the data.

  Findings still belong here; identities and magnitudes do not. Record the
  **class** and the **direction** — "cyclic conjugated ketones and thiones",
  "the worst cases requested well under half the states the manifold holds",
  "this class carries an error almost an order of magnitude larger than an
  ordinary single". A class is transferable chemistry and is what makes a rule
  applicable to a molecule never seen; a name is a lookup, and a magnitude is an
  expected answer. The same goes for spec ids and concrete state labels.

  **Scope is the five shared policy files.** An arm's own `TASK.md`/`SETUP.md`
  may name the molecules that arm was *given* — its input is not a leak, and
  geometry provenance has to stay auditable. What an arm file still may not
  carry is which of its molecules proved hard, what their answers are, or how a
  previous sweep scored them.

  Audit by searching all five files for the reference set's own molecule names,
  and for sweep-derived magnitudes (`MAE`, `n of m`, ratios, error ranges in eV
  or %). Expected count: zero. Operational thresholds are not examples and stay
  — a NOON bound, a weight floor, a gate in eV, a documented ORCA tolerance.
- Never restart the attempt counter or re-run an already-`converged`
  molecule without being asked.
- **Never resolve a missing input file by searching for its name.** A wildcard
  search for a missing `.gbw` will happily return one belonging to a
  **different molecule**, and nothing in the name says which system the
  orbitals describe. Link from the stage the orbitals actually came from, and
  verify the geometry file is byte-identical to the one in the run directory
  before submitting. [evidence: EVIDENCE.md#missing-moinp]
- **Never seed from a `.gbw` without checking the total energy of the run that
  produced it.** A guess is an input like any other and inherits nothing from
  the care taken downstream. A collapsed SCF can report a **positive** total
  energy for an ordinary bound molecule while printing `SCF CONVERGED AFTER`
  and `ORCA TERMINATED NORMALLY`; a CASSCF seeded from one aborts at CI
  initialisation with `NORB==0`, which reads as an active-space problem and is
  not one. A probe that *aborted* also leaves a `.gbw` on disk, which `%moinp`
  reads without complaint. One grep for `FINAL SINGLE POINT ENERGY`, and a
  glance at its sign and magnitude, is the whole check. Where a guess is found
  unusable, **rename it rather than deleting it** — an *absent* `moinp` aborts
  loudly in GUESS at zero macro-iterations, which is the failure mode you want,
  instead of silently seeding garbage.
  [evidence: EVIDENCE.md#collapsed-guess-scf]
- **Never take a plausible excitation energy as evidence a run is sound.** An
  energy *difference* cancels most of a corrupt inactive block, so the worst
  runs in a set can report the best-looking residuals — thousandths of an eV on
  wavefunctions hartrees above HF. The four readbacks before the ladder are what
  separate them, and a residual is not one of them.
- **Never solve an enlarged active space from a fresh guess when converged
  orbitals for a smaller one exist.** Starting cold lets the optimiser settle
  into a different, worse minimum, and reseeding from the converged `.gbw`
  recovers most of that gap. `MOREAD` from the smaller space is the default,
  and the staged buildup under rule D is the general case. The one honest
  exception is rule E's own orbital-count expansion, where continuing leaves
  the added orbital inert *by design* — and even there the reseeded variant is
  worth trying when the space is heterogeneous.

  Beware the diagnostic trap: comparing ground-state energies across two runs is
  only variational if `nel`, `norb` **and** `nroots` match. A different
  state-average optimises different orbitals, so a higher energy under a wider
  window is not evidence of a worse minimum. Reseeding is the clean test — if it
  recovers energy the minimum was bad; if it reproduces the same number to nine
  decimals the difference was the state-average.
  [evidence: EVIDENCE.md#fresh-guess-penalty]
- Never fabricate or estimate a literature value that isn't in
  `literature.csv`, or present a value from any source as literature-grounded
  when it isn't — if a real citation isn't there, say so. Chemical intuition
  may ground a decision anywhere in a run and may overrule the ladder or the
  cross-check (see "Databases"), but it is never *reported* as precedent:
  `grounded_in` stays empty, `grounding_type: chemical_intuition` is set, the
  reasoning is recorded, and the flag reaches any results export. The banned
  thing is the disguise, not the judgement.
- **Never write a fresh scoring/comparison script for a checkpoint without
  running it against at least one known-correct and one known-wrong case
  first.** Across a full scoring pass, every false verdict traced to a bug in
  throwaway Python written to check a batch of runs, not to a chemistry
  mistake — and each would have been caught by one known-pass and one
  known-fail case. Reuse and extend one scoring module across checkpoints
  rather than rewriting it; the rewrite is where the bug gets reintroduced.
  [evidence: EVIDENCE.md#scoring-script-bugs]
