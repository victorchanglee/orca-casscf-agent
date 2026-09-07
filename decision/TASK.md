# TASK: Decision-arm CASSCF / SC-NEVPT2 sweep over geometry set (no-target arm)

**Read this file first on every resume, including after every wake-up.** It
is the persistent objective; current progress lives in `runs/`, `molecules/`
and `logs/` below, not here.

**This arm was called `blind/` until 2026-09-06 and is now `decision/`.** The
rename was mechanical: only the directory, `env.sh`'s `$DECISION`, the tools'
`BASE`, and the live `.gbw`/`moinp` pointers in `runs/*/state.json` and
`molecules/*.json` were rewritten. The append-only record was deliberately
**not** rewritten — `runs/*/verdict.md`, `logs/decisions.csv`, and every
`attempt_NN/*.inp` and `*.out` still say `blind/`, because they are the record
of runs that actually happened under that path. Read a `blind/` path in any of
those as this directory. The arm was and remains blind to the reference
benchmark while deciding; the new name says what it does, not what it cannot see.

## Objective

Run the ordinary, fully-autonomous CLAUDE.md decision pipeline — Claude sizes
the active space, multiplicity, state-average and method itself, from
`database/literature.csv` precedent or the disclosed chemical-intuition
fallback — on the same molecule geometries an external reference benchmark
used (`decision/structures/*.xyz`, 86 files). No spec, orbital description, state
count, or energy from that benchmark is ever consulted while deciding. Every
molecule is sized, run, and escalated the same way any new molecule would be
anywhere else in this project: nothing here is a given control to realise,
and rule E (resizing the space when a converged run still clips correlation)
applies in full — sizing the space *is* the job.

The point is to see how ordinary per-molecule chemical judgment, with zero
access to the answer, compares to the reference benchmark's own
literature-calibrated choices. **Scoring is not part of this task and does
not happen here.** Once a molecule reaches a final outcome, its results are
simply recorded (see "Rolling results" below); an independent process with
access to the reference answer key does the comparison later, entirely
outside this directory and outside this task.

This is a clean run: every molecule starts fresh at attempt 1, sized without
ever having seen a reference answer.

`decision/` currently holds this file, `SETUP.md`, `structures/` (86 `.xyz`), the
symlinks, the empty `runs/` `logs/` `molecules/` directories, and the reusable
helper staging directories (`hf_ref/`, `mcrpa/`, `mp2nat/`, `probe/`) plus
`code_split_spec.sh`. Setup is done — see `SETUP.md`; source `env.sh` before
running anything. **No molecule has been started.**

## Isolation — read this before touching anything

The whole exercise is worthless if whatever decides the chemistry has seen
the answer.

- **In bounds:** `decision/structures/*.xyz` (bare geometries only — Angstrom,
  ORCA-ready) and `database/literature.csv` (used exactly as CLAUDE.md's
  "Starting a new molecule" describes, including for these same molecules —
  several have independent literature precedent that predates and is
  separate from the reference compilation these geometries were drawn from).
- **Out of bounds, absolutely:** `questdb/questdb/cas_docx/` (and its
  `cas/` target), `questdb/questdb/quest_json/`, and anything sourced
  from the reference benchmark's active-space tables or TBE files.
  Never open, grep, or re-ingest either into this arm. Those files
  exist so a *different*, target-informed arm can reproduce the reference
  benchmark's own numbers under given controls (see `questdb/TASK.md`);
  consulting them here while making active-space, expansion, or
  state-ordering decisions would turn the benchmark into a self-fulfilling
  check.
- **`baseline/benchmark/` and `energies/` are out of bounds** — these were
  not named here before, and they are the shortest paths to the answer.
  `baseline/benchmark/reference_table.csv` is the complete labelled key: per
  state, its assignment, its active space (`ref_nel`/`ref_norb`,
  `state_average`), and its energy (`SC-NEVPT2`, `TBE_AVTZ`). The same
  directory holds the scored outputs (`report.txt`, `scored_states.csv`,
  `decision_*` (formerly `blind_*`)), which carry those values *plus this arm's own residuals* — a
  file telling you which of your molecules came out wrong is the most
  contaminating thing in the repository, because it can retarget a decision
  without ever quoting a number. `energies/` holds `sc_nevpt2.csv`.

 
- **`questdb/molecules/` and `questdb/runs/` are also out of
  bounds.** Those sidecars were built *from* the reference spec tables
  (`grounding_type: "questdb_replication"`) — reading one to see what active
  space "worked" for a molecule is the same leak as reading `cas_docx`
  directly, just one hop removed.
- **No state-count matching either.** There is no given spec here, so there
  is no state-average to copy from one — `nroots` is sized the same way it
  would be for any ungrounded molecule (literature precedent, or CLAUDE.md's
  rule-E gap/edge checks on your *own* converged run), never from the
  reference benchmark's state count.
- If a `literature.csv` row grounding a decision turns out to have
  `reference_doi`/`reference_short` pointing at the reference benchmark
  itself (`ct5c00975` or its own earlier source paper series), it is the
  benchmark's own answer, not independent precedent — don't use it to
  ground a sidecar here. Fall back to another analogue or the disclosed
  chemical-intuition path.
- **Naming is not a puzzle here.** Each `.xyz` is just a molecule to size and
  run, identified from its own formula and geometry the normal way — nothing
  here needs to be joined against any external spec table. `mol_id` = the
  `.xyz` stem, unmodified (`acetaldehyde`, `formaldehyde_1`,
  `streptocyanine-c3`, ...). Multiple numbered variants of one name are
  different geometries; treat each as its own molecule.

## Setup — already done, see `SETUP.md`

Symlinks, `env.sh` and the `molecules/`/`runs/`/`logs/` directories are all
in place and verified; `structures/` holds 86 `.xyz`. The how-to, and the
`CASSCF_AGENT_BASE_DIR` gotcha (a symlinked `code/` resolves back to the repo
root, so the symlink alone will not keep runs in this directory), live in
`SETUP.md`. Read it only if something is missing.

There is no index step in this arm: `mol_id` is the `.xyz` stem, unmodified.

## Per-molecule sidecar

Same as any new molecule under CLAUDE.md's "Starting a new molecule" — not a
copied control:

- `python -m casscf_agent propose --mol-id <mol_id> [--name TERM ...]`
  against `database/literature.csv`, judged for genuine chemical analogy
  (same chromophore / same metal+oxidation+coordination), never a bare name
  or count match.
- No analogue → the disclosed chemical-intuition fallback: state target
  orbitals, derive `(nel, norb)` from AVAS/electron-counting, record the
  reasoning at citation-level rigor, `grounding_type: "chemical_intuition"`,
  `grounded_in: []`.
- `expected_active_elements` required, same as everywhere else.
- `nroots`: size from literature precedent (`nroots_per_mult`,
  `low_lying_states_eV`) or, absent that, a small starting window (2-3 roots
  per multiplicity) — rule E's edge/gap checks are what grow it from there,
  same as any blind molecule. Never from the reference benchmark's state
  count.

## Run loop

**Several molecules may be in flight at once. DECISIONS are still taken one
molecule at a time**. Concurrency is granted on the
scheduler, never on the judgement — which is the thing this task actually
produces.

The distinction is what makes it safe, so it is worth stating exactly. The
expensive resource is not the cluster, it is *attention*: the ladder is a
sequence of one-change-at-a-time decisions, each read off the previous
attempt's output. Submitting, waiting and parsing are mechanical and
parallelise freely. Reading a molecule's output, applying the ladder to it,
and writing its `verdict.md` entry is the attention-limited step, and holding
several of those *open* at once is how a readback gets skimmed, a state gets
paired by energy order, or an acceptance condition gets written after the
number instead of before it. Every error in this arm's history — the
mis-rendered AVAS block, the ground root read from an iteration log, the
wrong multiplicity block compared against HF — happened that way. So the
previous blanket ban is replaced by conditions that target the actual failure
mode rather than the wall-clock.

**Five conditions. Concurrency is permitted only while all five hold.**

1. **Serialise the readback.** When a job lands, complete that molecule's
   four readbacks, ladder decision and `verdict.md` entry **to the end**
   before opening another molecule's output. Never interleave two molecules'
   analyses. A queue of finished jobs waiting to be read is fine and costs
   nothing; a half-read molecule is the thing that must not exist.
2. **Write the acceptance condition BEFORE the job is submitted**, into
   `verdict.md` — what result would count as success, what would count as
   failure, and which readback decides it. This is CLAUDE.md's own rule
   ("set the acceptance condition on the readback *before* submitting") and
   under concurrency it is what makes the analysis order-independent: when
   the output lands you are checking a committed criterion, not improvising
   one against a number you can already see.
3. **One attempt in flight per molecule, still.** A molecule with an
   undecided attempt does not get a second submission. Concurrency is across
   molecules, never within one — the ladder is a sequence and stays one.
4. **Cap the number of molecules with an UNREAD result**, not the number of
   jobs. Default **10**. That is a judgement, not a measurement: raise it only
   if a full batch has gone through with every readback recorded and no fix
   reused (condition 5), and drop back the moment one is skimmed. Queued and
   running jobs are uncapped.
5. **Never let a batch become a pipeline.** Each molecule's diagnosis and fix
   come from *its own* output. If two molecules in a batch receive the same
   fix without independent evidence for each, that is the signal concurrency
   has degraded into "one procedure over many molecules" — CLAUDE.md's
   opening warning, and the failure that batching makes tempting. Return to
   strictly serial working until the cause is understood, and say so in
   `verdict.md`.

**"Finished" is unchanged**: every spec a molecule split into has a final
outcome in its own `verdict.md` — converged with the four readbacks passed,
its rule G probe run and its rule E rank census recorded, or `needs_review`
with a specific reason, or a give-up condition actually fired.

If in doubt, drop to one molecule at a time. Throughput is worth nothing here
if the decision behind a number can't be reconstructed afterwards.

Two things this rule does **not** forbid:

- **Helper jobs for the molecule you are on.** Its HF reference, its MP2
  natural orbitals, its MCRPA probe, a state-specific probe — submit those
  in parallel with each other freely. They belong to the same molecule and
  are read together.
- **CLAUDE.md's own narrow guess-ordering exception** (energy-ordered SCF vs
  occupation-ordered MP2 natural orbitals under `! UseSym`), which is still
  two labelled candidates for one already-determined fork on one molecule.

Starting molecule N+1 while molecule N waits on the scheduler is now
explicitly **allowed** — that was the whole point of the change, and it is
what the five conditions above are there to make safe. What remains forbidden
is starting N+1 while N's *output is already sitting unread*: read it, decide
it, write it up, then move. Condition 1, restated, because this is the one
that actually gets broken under time pressure.

Then, per molecule: CLAUDE.md's normal loop, full ladder A–H (rule E
included — this is where the active space actually gets sized):

1. Render + submit, wait.
2. Four readbacks before believing anything. Readback 3 (realised space) has
   nothing external to check against — check the realised space against
   *your own sidecar's* stated target (AVAS AOs / natural-orbital window),
   the same discipline applied to any grounded space, just checked against a
   self-authored target instead of a copied one.
3. Escalate per the full ladder; one change per attempt.
4. Use the full attempt budget (`max_attempts`, default 8) — see CLAUDE.md's
   give-up conditions for when a molecule is actually done.
5. On genuine exhaustion or a fired give-up condition: `needs_review` with
   the specific reason.
6. Once converged + readbacks pass: **SC-NEVPT2 only** — PC-NEVPT2 is out of
   scope for this sweep, don't compute it.

**A molecule is not necessarily one job.** CLAUDE.md's rule E says this
directly: where a molecule's states genuinely want different active spaces
(a valence n→π\* and a diffuse/Rydberg state aren't well served by the same
orbitals), run them as separate calculations, each with its own sidecar,
attempt sequence and `verdict.md` — several small CI problems cost less than
one covering everything, and forcing every wanted state into one
state-average dilutes the orbitals across states with no reason to share
them. The reference benchmark itself does exactly this per molecule
(different specs for different excitation classes), so a blind molecule
needing the same split is expected, not a deviation from the task.

The trigger for a split must be **this molecule's own convergence evidence**
— a converged run whose ground CI weight and readback-3 composition show one
class of state is well described and another structurally isn't (rule G's
MCRPA probe for a suspected Rydberg state, or a state that the space
demonstrably cannot reach per rule E's "block whose two lowest roots
straddle a target... is missing the orbital that state needs") — never the
reference benchmark's own spec count, which stays out of bounds throughout
(see Isolation). Where a molecule is split, each resulting spec is its own
line in `logs/results.csv` and gets its own `mol_id__sNN`-style subfolder
under `runs/` (mirroring `questdb`'s `<canonical_name>__sNN`
convention, purely for bookkeeping — not a copy of the reference benchmark's
spec count or grouping).

## Recording: one `verdict.md` per molecule (or per split spec)

`runs/<mol_id>/verdict.md` — the sidecar's grounding and reasoning, every
attempt's diagnosis/action/reasoning, readback results at convergence, final
CI-based state classification (character, excitation rank), and outcome.
Append each attempt to `logs/decisions.csv` too, but the verdict is the
narrative record, not the CSV — every molecule here needs its own
`verdict.md`. Where "A molecule is not necessarily one job" above fires,
that's `runs/<mol_id>__sNN/verdict.md` per spec instead, each one recording
*why the split happened* (the specific evidence, not "the benchmark used two
specs") as its first entry.

Every sidecar and every results row must carry `grounding_type` through
(CLAUDE.md's chemical-intuition-fallback disclosure requirement) so a later
reader can separate literature-grounded from intuition-grounded picks.

**Write the verdict and the CSV row in the SAME step, or they drift.** Two
files written as two steps do not stay in sync over a long session, and the
drift is silent in both directions — the reasoning is sound and only one
destination receives it. Wrap them in one helper that writes both or raises,
and write `verdict.md` first so a failure can never leave a CSV row with no
per-molecule entry. Audit periodically that every molecule with a same-day
`decisions.csv` row also has a same-day `verdict.md` entry.

## Rolling results — no scoring here

Append to `logs/results.csv` per finished molecule (or per finished spec,
where split): `mol_id, state_label, ci_character, method, computed_eV,
grounding_type, grounded_in, outcome`. `method` is `SC-NEVPT2` (the only
level computed here — see Run loop step 6). No `reference_published_eV` /
`tbe_eV` / residual columns — this arm has no access to that data and must
not fabricate placeholders for it. Scoring against the reference benchmark's
own tables happens outside this arm, by something that has both sides; do
not attempt it here even informally.

## Resuming after a wake-up

1. Read this file.
2. Confirm nothing from `questdb/questdb/cas_docx/`,
   `questdb/questdb/quest_json/`, or `questdb/molecules/`/`runs/`
   has crept into `molecules/`, `runs/`, or `logs/` since the last session.
3. Find the first `mol_id` alphabetically (by `.xyz` stem in `structures/`)
   with no `verdict.md` final outcome — for a molecule already split into
   `mol_id__sNN` specs, check each spec's own `verdict.md`.
4. Continue the run loop from there; don't restart a legitimately finished
   molecule/spec or reset an in-progress attempt counter.
5. **Resume in alphabetical order, under the run loop's five concurrency
   conditions.** Several molecules may be carried forward at once, but each
   one's readback and ladder decision is taken to completion before the next
   molecule's output is opened, and no more than 4 may hold an unread result.
   Where a previous session left several molecules unfinished, clear the
   *unread results* first — a finished job nobody has read is the one piece
   of state that silently expires, because the reasoning that motivated it is
   gone.

## Cheap checks that catch silent failures

Each of these is one command or one glance, and each catches a class of
failure that otherwise looks like a chemistry result. They are stated as
practice, not history.

**Grep for an existing helper before writing one.** Parsers, classifiers and
scorers for ORCA output are where wrong verdicts come from, far more often
than the chemistry is. Search before building.

**Never trust a derived classifier before running it against one known-pass
and one known-fail case.** A threshold that has not been shown to separate
two cases you already know the answer for is a guess wearing a number.

**Check the total energy of any run before seeding from its `.gbw`.** A
collapsed SCF can print `SCF CONVERGED AFTER` and `ORCA TERMINATED NORMALLY`
while reporting a **positive** total energy for a bound molecule, with no core
orbitals in its MO listing and no energy ordering. A CASSCF seeded from one
aborts in a way that reads as an active-space fault and is not. An *aborted*
probe also leaves a `.gbw` that `%moinp` reads without complaint. Orbital and
electron counts cannot see any of this; the energy can. Where a guess is
unusable, **rename it rather than deleting it** — an absent `moinp` aborts
loudly in GUESS, which is the failure mode you want.

**Seed from the best converged `.gbw`, not the most recent.** A later attempt
can converge to a worse solution — the tell is a ground-state CI weight near
1.00, a non-correlating single determinant where earlier attempts correlated
normally. Compare attempts only at identical `nel`/`norb`/`nroots`; across a
resize or a changed state-average the comparison is meaningless.

**Read every attempt of a spec, not just the newest.** A verdict computed from
one attempt describes that attempt, not the spec.

**A killed job leaves a directory with an input and no `JOB_FINISHED`.** Treat
those as *not run* — a partial `.out` parses into plausible-looking nonsense.

**MCRPA probes mislead in four ways, all cheap to gate.** Spurious null roots
at `E = 0.000000` — discard by energy, never by position, since the count
varies between runs. Unnormalisable eigenvectors — a printed contribution is a
*squared* coefficient and cannot exceed 1, so check the largest weight in the
whole run before reading any state. Complex RPA roots on open-shell
references — `TDA true` (manual 5.8) is the documented fix. And the amplitude
tag differs between the two: full RPA prints `(+)`, TDA prints `( )`, so a
parser keyed on one reports the other as empty. Scan every state, not the
first few; a Rydberg signature can appear well down the list. CLAUDE.md rule G
carries the detail.

For this arm the first rule collides with Isolation and **isolation wins**:
`energies/` and `baseline/benchmark/` are out of bounds *including for helper
reuse*, because a repo-wide grep lands in directories holding the answer key,
and reading a scorer there means reading what it scores. Search `decision/`,
`code/` and `manual/`. If something you need appears to exist only out of
bounds, rewrite it here from CLAUDE.md and the ORCA manual rather than opening
it.
