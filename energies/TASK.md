# TASK: Target-matching CASSCF / SC-NEVPT2 sweep against sc_nevpt2.csv

**Read this file first on every resume, including after every wake-up.** It
is the persistent objective; current progress lives in `runs/`, `molecules/`
and `logs/` below, not here.

## Objective

Reproduce the reference vertical excitation energies in `sc_nevpt2.csv`
using this project's ordinary, fully autonomous CASSCF decision pipeline —
the agent sizes the active space, multiplicity, state-average and method
itself, grounded in `database/literature.csv` precedent or the disclosed
chemical-intuition fallback (CLAUDE.md's "Starting a new molecule"), exactly
as it would for any new molecule anywhere else in this project. **Every
decision — active space, mults, nroots, method, and every escalation-ladder
action — is made by the agent, from `literature.csv` and chemical
intuition. Nothing here is inherited from another arm (`blind/`,
`target/`, `questdb/`, `no_rules/`) and nothing here is a given
control to realise.**

What makes this arm different from a blind sweep: `sc_nevpt2.csv` **is**
consulted throughout, on purpose. After every attempt that converges and
passes the four readbacks, compare the computed state energies against
`sc_nevpt2.csv` (see the pairing rule below — this arm's data carries no
state label, so pairing works differently from CLAUDE.md's default) and
explicitly decide whether the match is close enough to call the molecule
done, or whether the residual is evidence the run needs another
escalation-ladder pass. Same ladder, same one-change-at-a-time discipline as
always — the reference just now also informs **when to stop**, not what
number to write down. Use up to **`max_attempts = 8`** per spec before
falling back to `needs_review`. **Several molecules may be in flight at once,
but decisions are taken one molecule at a time** — see "Concurrency" below.

**Contrast with `questdb/`, which this arm is deliberately not.**
`questdb/` reproduces a *given calculation* — active space,
state-average, irrep assignment all come from a published spec, and the
task is realising that spec correctly (CLAUDE.md's "controls, not
decisions"; rule E is explicitly disabled there because resizing a given
control isn't the point). This arm has none of that recipe. `sc_nevpt2.csv`
gives bare `(molecule, energy)` pairs — no active space, no orbital
description, no state label, no multiplicity, no method beyond "SC-NEVPT2"
implied by the filename, nothing about *how* those numbers were produced.
That's deliberate, and it's now even more literal than it first was — the
file was stripped down to exactly two columns specifically to remove state
labels and character annotations that could otherwise have let a
"chemical-intuition" decision quietly become a lookup. It makes
`sc_nevpt2.csv` play the same role here that an unassigned experimental
UV-Vis or photoelectron peak list plays for a real computational chemist: a
set of numbers to explain, with no assignment handed over, not a recipe to
copy. The question this arm answers is **how well ordinary chemical
judgment, informed only by the bare numbers it's trying to match, can
converge on the right answer** — closer to how a chemist matches a computed
stick spectrum against an observed one than to a reproducibility check.
Every active-space, multiplicity, root-count and escalation choice must
still come from `literature.csv` precedent or the agent's own chemical
intuition, exactly as it would with no reference in view at all; the
reference only ever answers "are we close, and if not, does the gap look
like a coverage problem or a character problem" — never "what active space
should this be."

## How the reference may and may not be used

- **May:** use the **row count** for a molecule (all rows, since the file
  has no multiplicity or state-count breakdown) as a floor on the total
  number of states worth having converged, summed across whatever
  multiplicities the agent itself decided to compute — same convention
  `target/TASK.md` uses for its own bare energy list.
- **May:** use the **energy range** the rows span to judge whether a
  converged window's own range falls short of it — a coverage gap (too few
  roots, or nroots split wrong across mults), fixed by requesting more
  roots per the ordinary ladder, never by nudging any value.
- **May, with an explicit caveat every time:** compare individual computed
  energies against individual `sc_nevpt2_eV` values to judge overall
  plausibility and decide whether to stop. Because this arm's data carries
  **no state label at all**, there is no character to pair by — CLAUDE.md's
  default "match by character, never energy order" cannot be followed here,
  since there is nothing to match on except energy order. **Pair by
  ascending energy**: pool all of a spec's converged, NEVPT2-level state
  energies (across every multiplicity computed, referenced to the same
  ground state as CLAUDE.md's absolute-energy convention requires) into one
  sorted list, sort the molecule's `sc_nevpt2.csv` rows the same way, and
  match position-for-position up to the shorter list's length. This is a
  **deliberate, disclosed deviation** from CLAUDE.md's default scoring rule,
  justified only by the total absence of assignment data in this arm's
  file — treat every resulting pair as **identity-unconfirmed**: it says two
  numbers landed at the same rank in their respective sorted lists, not that
  they are the same physical state. Report it that way in `verdict.md` and
  `logs/results.csv`, never as a confirmed character match.
  - If the computed list is shorter than the reference list, the unpaired
    high-energy reference rows are `NOT_COMPUTED` — a coverage gap, not
    evidence of a wrong value.
  - If the computed list is longer, the unpaired high-energy computed states
    are reported and dropped from the residual, not discarded from the
    record — CLAUDE.md's "a computed state with no reference counterpart
    must be dropped, not paired."
  - **Under the narrow-average protocol the pooled list is assembled from
    SEVERAL calculations, so two more rules bind before it is sorted.**
    (i) Pool through **absolute** energies — `dE(m,k) = E(m,k) −
    E(ground_mult, 0)` — and state in `verdict.md` that the pooled list
    spans more than one orbital set, since each calculation relaxed its own.
    (ii) Where the **same state is produced by more than one calculation**,
    take it from the **narrowest window containing it** (CLAUDE.md rule E),
    and fix that rule *before* looking at any residual. Selecting instead by
    whichever calculation gave the closest — or the lowest — energy is the
    failure CLAUDE.md records under `EVIDENCE.md#probe-before-grep`: "a
    selection rule chosen for one purpose had silently decided a different
    question." Record which calculation each scored state came from, in
    `logs/results.csv`, so the selection is checkable.
- **May not:** write, average toward, or nudge any energy that didn't come
  out of an ORCA `.out`. The ascending-order pairing above decides *residual
  size for stopping purposes* — it never licenses writing a reference value
  into a results row, however tight the match looks.
- **Declare every reference-informed decision as such** in `verdict.md` —
  "ascending-pairing residual against sc_nevpt2.csv was N eV, read as a
  rule-E coverage gap, expanded nroots" is a different kind of log line than
  an ordinary rule-E entry driven by the run's own boundary NOONs, and a
  reader must be able to tell them apart.
- **The stopping point still applies.** CLAUDE.md: "where every structural
  check has passed and a residual still stands, that is the stopping
  point... inventing a further change is fitting to the expected answer one
  variable at a time." Once the space is verified sound (four readbacks)
  and the ladder has nothing structural left to try, record the residual as
  measured and close the spec — don't keep escalating against a clean run
  just because the ascending-paired number isn't closer. This arm's license
  to consult the reference is a license to *notice* a structural problem
  sooner and to *judge when to stop*, not a license to chase digits once the
  chemistry checks out.
- `literature.csv` grounding is unaffected by any of this — ground the
  initial space the normal way, independent of what `sc_nevpt2.csv` says.

## Data and its quirks

```
sc_nevpt2.csv      molecule, sc_nevpt2_eV  (two columns only)
structures/*.xyz   198 geometry files (this arm's own copy)
```

- **No state label, multiplicity, header, or source file survives in this
  file** — it was deliberately stripped to exactly `molecule, sc_nevpt2_eV`
  to remove any assignment information that could contaminate a
  "chemical-intuition" decision. Never try to recover that information from
  another arm's data (`blind/`, `target/`, `questdb/`'s `cas_docx`/
  `quest_json` tables, or a `literature.csv` row that itself traces back to
  the same QUEST/QUESTDB compilation) — doing so reintroduces exactly the
  contamination the stripped format exists to prevent. Determine which
  multiplicities to compute purely from the molecule's own chemistry
  (ground-state electron-count parity, ordinary low-lying excited-state
  manifolds for the chromophore) — the same discipline as sizing any blind
  molecule with zero reference in view.
- **Some cells hold more than one number, some with `–` placeholders** (e.g.
  `zno`: `"– – 0.519 –"`, `"3.933 3.883 3.792"`; `acrolein`:
  `"8.328 8.006"` — evidently several method/basis columns collapsed into
  one field by whatever stripped the original compilation down to two
  columns). Do not average, sum, or arbitrarily pick the first value.
  Record the ambiguity in `verdict.md` and either exclude that row from the
  molecule's target list with a note, or use only a value independently
  justifiable as the intended one — never guess silently.
- **Molecule names are lowercase, not always literal formula** (`alch2`,
  `bef`, `sco`) and don't always match `structures/` filenames directly —
  see Step 0.

## Setup and Step 0 — see `SETUP.md`

Directory setup (symlinks, `env.sh`, `molecules/`/`runs/`/`logs/`) is **done**.
**Step 0 is NOT**: `logs/mol_index.csv`, mapping each of the 84 `sc_nevpt2.csv`
molecule names to one of the 197 `structures/*.xyz` by formula and
connectivity, does not exist yet and must be built before the first
submission. The resolution rules, the numbered-variant cases and the
`needs_review` convention for genuine ambiguity are in `SETUP.md`.

Once built, **that index is the queue** — not a directory glob.

## Per-molecule sidecar

Same as any new molecule under CLAUDE.md's "Starting a new molecule" — a
decision, not a lookup:

- `python -m casscf_agent propose --mol-id <mol_id> [--name TERM ...]`
  against `database/literature.csv`, judged for genuine chemical analogy
  (same chromophore / same metal+oxidation+coordination) — a name match
  alone is not analogy. If a candidate row's `reference_doi`/
  `reference_short` turns out to trace back to this same QUEST/QUESTDB
  compilation, treat it as the benchmark's own answer, not independent
  precedent, and fall back to another analogue or chemical intuition.
- No genuine analogue → the disclosed chemical-intuition fallback: state
  target orbitals, derive `(nel, norb)` via AVAS/electron-counting,
  `grounding_type: "chemical_intuition"`, `grounded_in: []`, reasoning
  recorded at citation-level rigor.
- `expected_active_elements` required, as everywhere else.
- `mults`: chosen independently from the molecule's own chemistry — nothing
  in `sc_nevpt2.csv` names a multiplicity. `nroots`: sized from literature
  precedent, padded, and checked against the molecule's total row count in
  `sc_nevpt2.csv` (a floor on the *total* across all mults, not a per-mult
  breakdown — see "How the reference may be used"). Rule E's own edge/gap
  checks still grow it further from the run's own output.

  **That floor is on the UNION of the molecule's calculations, not on any
  one of them.** Under the narrow-average protocol below, a molecule with
  twelve reference rows is covered by four or five small calculations whose
  distinct states total twelve or more — not by one twelve-root average.
  Sizing each individual calculation up to the row count would reinstate
  the exact mistake the protocol change was made to remove. Record the
  per-calculation windows and the union count in the sidecar, so the floor
  check is auditable across the set.
- **Prefer NARROW state-averages and SEVERAL calculations per molecule.**
  Target **2–5 roots per calculation**, grouped so that the states sharing a
  calculation are ones that genuinely want the same orbitals — same
  multiplicity block pair, same character class (valence n→π\*, valence
  π→π\*, Rydberg), same irrep where symmetry is in use. A molecule needing
  eight states is normally **three or four small calculations**, not one
  eight-root average. This is CLAUDE.md's own guidance applied as the
  default rather than as an exception: "Prefer narrower state-averaged
  windows"; "Bound the state-average, and SPLIT rather than widen past the
  bound"; "A molecule is not the unit of work."

  **Two constraints that still bind, and shape how the splitting is done:**

  - **Keep the ground state in every block-averaged calculation** that
    reports excitation energies from it. CLAUDE.md's "run both
    multiplicities in ONE job when a triplet is the target" is about the
    *reference point*, not about width: a triplet-only block reports gaps
    from its own lowest triplet and the HF gate becomes inapplicable. A
    narrow singlet+triplet job (say `nroots 2,1`) satisfies both rules at
    once.
  - Where separate **jobs** are genuinely needed, combine them through
    **absolute** energies — `dE(m,k) = E(m,k) − E(ground_mult, 0)` — and
    record that each job relaxed its own orbitals, so `dE` is a difference
    between two orbital sets.

  **Why this replaced the previous "one job per molecule" default.** A wide
  pooled average optimises one orbital set across states that do not want the
  same orbitals, and the resulting error is large enough to swamp the effect
  of the active space itself — a correctly sized space under a badly chosen
  average still gives a poor energy. The justification is CLAUDE.md's own,
  and stands on its own: "Prefer narrower state-averaged windows"; "Bound the
  state-average, and SPLIT rather than widen past the bound"; "A molecule is
  not the unit of work." It says how wide an average to take, never which
  states exist or where they lie.

- **What is deliberately NOT changed: the ascending-energy pairing rule
  below.** Pairing that used each reference row's multiplicity would score
  better, and it is **not** adopted: the multiplicity of a *reference* row is
  assignment information this arm's file deliberately does not carry, and
  importing it is exactly the contamination the stripped format exists to
  prevent. A pairing rule chosen because it improves the residual is a rule
  chosen from the answers. The pairing convention stays as
  written, with its limitations recorded per molecule.

## When one hypothesis isn't enough: specs

Rule E grows an active space incrementally from evidence in its **own**
converged run (boundary NOONs, root-count gaps) — the right tool when a
hypothesis is basically the right chemistry and just undersized. It is
**not** the tool for "this hypothesis is the wrong chemistry" — e.g. a
π-only space when the reference's energy range implies a state no valence
window can reach without rule G's MCRPA identification step first, a lone
pair the first guess never named at all, or a hypothesis that structurally
cannot produce a state of the needed character no matter how far rule E
grows the window.

When a converged, readback-sound run under the current hypothesis can be
shown — **by the CI character of its own converged states, not by "the
ascending-paired residual is still large"** — to be structurally incapable
of reaching a state the reference's row count/energy range implies exists,
the agent may open a second, genuinely different active-space hypothesis as
a new **spec**:

- **Naming:** `mol_id = <csv_name>` for the first hypothesis; a revised
  hypothesis is `<csv_name>__s01`, `__s02`, ... under `molecules/` and
  `runs/`, each with its own `state.json`, its own `max_attempts = 8`, and
  its own `runs/<mol_id>/verdict.md`.
- **Bar for opening one:** name the *specific structural* reason the prior
  hypothesis can't reach the missing state(s) — composition, character,
  orbital manifold, the same kind of evidence rule G's diffuseness check or
  rule D's element/shell checks already produce — never "the paired residual
  is still large." Cite it in the new spec's `verdict.md` opening entry,
  naming which prior spec/attempt demonstrated the limitation.
- **Cap: read from `energies/specs.csv` (`molecule, n_specs`), not
  recomputed here.** That file is precomputed once from `sc_nevpt2.csv`'s own
  row count per molecule (`acetaldehyde,2` ... `tetrazine,19`).

  **It moved here from the repo root on 2026-08-25 (user), and
  `specs_snapshot.csv` was deleted as redundant.** Its old rationale — living
  at the root so `blind/` and `no_rules/` could share the spec budget without
  seeing `sc_nevpt2.csv` — no longer applies, and on inspection never did:
  `blind/TASK.md` does not reference it at all, and `no_rules/TASK.md`
  mentions it only as history for why its geometry set is 86 molecules.
  **This arm is its only reader**, so it now lives with its reader. Two things
  the move fixes and one it costs:
  - it ends the recurring loss — the root copy was destroyed twice by
    `git clean -fd`, which is why a snapshot existed at all; `energies/` is
    gitignored, so the file now survives cleans and the snapshot is
    redundant, exactly as the deletion assumed;
  - it removes a standing isolation hazard rather than creating one: had
    another arm ever taken the old rationale literally, it would have been
    reading a file out of the directory that also holds `sc_nevpt2.csv`;
  - the cost is that the per-molecule effort cap is no longer trivially
    shared. If a cross-arm comparison ever needs it, copy the file to the
    other arm rather than pointing that arm into `energies/`.

  Treat it as read-only from here: this arm computed it,
  but must not silently recompute or drift from it mid-sweep. A molecule's
  `n_specs` is the *maximum* specs open at once, never a target — the
  per-spec structural bar above still gates every individual spec, so the
  cap is rarely approached in practice. If a molecule exhausts its `n_specs`
  cap without an acceptable match, that's `needs_review`.
- **Ordinary rule-E/D escalation never triggers a new spec.** Growing,
  rotating, or reconverging the *same* hypothesis stays inside the current
  spec's own attempt chain; a new spec is reserved for a structural ceiling
  the current hypothesis cannot escalate past.
- **Nor does splitting a spec's states across several narrow calculations.**
  A spec is one *chemical hypothesis* — one active space, one claim about
  which orbitals the states use. The narrow-average protocol runs that one
  hypothesis as several small windows, which is a **protocol stage, not a
  new hypothesis and not an escalation**. Enumerate a spec's planned
  calculations in its sidecar up front (window, mults, `nroots`, which
  states each is meant to carry), label them `<mol_id>/calc_<NN>`, and give
  each its own attempt chain under the ladder. `max_attempts = 8` counts
  **ladder escalations within one calculation**, never the number of
  calculations — otherwise the protocol itself would consume the escalation
  budget. Charging window splits against `n_specs` would be the same
  mistake one level up: they are not competing hypotheses and must not draw
  on that cap either.
- **Cost note, so the split isn't refused as expensive.** Several 2–5-root
  calculations are not more expensive than one 12-root average — CI cost is
  set by the determinant dimension, which is nearly independent of root
  count (CLAUDE.md: "Size resources by CI DIMENSION, never by root count"),
  and each narrow job reseeds from the spec's converged `.gbw` rather than
  starting cold. What does multiply is the per-job SCF and integral
  transformation, which scales with the molecule and basis; size walltime
  for that stage independently, as CLAUDE.md's "a trivial active space is
  not automatically a cheap job" already requires.
- **Molecule-level result:** once a molecule reaches a final outcome (best
  spec's match, or `needs_review` after all opened specs are exhausted),
  `logs/results.csv` records which spec produced the reported numbers.

## Concurrency

**Several molecules may be in flight at once; DECISIONS are still taken one
molecule at a time.** Concurrency is granted on the scheduler, never on the
judgement. Submitting, waiting and parsing are mechanical and parallelise
freely; reading a molecule's output, applying the ladder and writing its
`verdict.md` entry is the attention-limited step, and holding several of
those *open* at once is how a readback gets skimmed or an acceptance
condition gets written after the number instead of before it.

**Five conditions, all of which must hold:**

1. **Serialise the readback.** When a job lands, take that molecule's four
   readbacks, ladder decision and `verdict.md` entry to the end before
   opening another molecule's output. A queue of finished-but-unread jobs is
   fine; a half-read molecule is not.
2. **Write the acceptance condition BEFORE submitting**, into `verdict.md`.
   Under concurrency this is what makes the analysis order-independent — when
   the output lands you check a committed criterion instead of improvising
   one against a number already in view.
3. **One attempt in flight per calculation.** Concurrency is across molecules
   and across a spec's *sibling* calculations, never within one attempt
   chain.
4. **Cap molecules holding an UNREAD result at 4**, not jobs. A judgement,
   not a measurement: raise it only after a full batch has gone through with
   every readback recorded, and drop back the moment one is skimmed.
5. **Never let a batch become a pipeline.** Each molecule's diagnosis comes
   from its own output. Two molecules receiving the same fix without
   independent evidence for each is the signal that concurrency has degraded
   into "one procedure over many molecules" — return to serial working and
   say so in `verdict.md`.

**Two things specific to this arm, which a blind sweep does not face:**

- **The narrow-average protocol makes concurrency natural, in one direction
  only.** A spec's **anchor** calculation must converge first, because every
  sibling reseeds from its `.gbw`. Once it has, the spec's remaining narrow
  calculations are independent of each other and should go out **together** —
  that is the intended speedup, and it costs nothing in judgement because
  their windows were all decided up front in the sidecar.
- **Reference contamination gets easier under batching, so guard it.** This
  arm compares against `sc_nevpt2.csv` after every attempt. With several
  molecules in view at once it becomes easy to let one molecule's residual
  shape another's decision — "these two look similar, the fix that worked
  there should work here." That is not a permitted use of the reference under
  "How the reference may and may not be used", and it is the batching version
  of the same error. Each molecule's reference comparison informs **that
  molecule's** stopping decision and nothing else.

If in doubt, drop to one molecule at a time.

## Run loop

CLAUDE.md's normal loop, full ladder A–H — rule E applies in full within a
spec, since the active space is this arm's own decision, not a copied
control. Per spec (starting with each molecule's first):

1. Sidecar (inherited from nothing — always freshly grounded here). It now
   also **enumerates the spec's planned narrow calculations** — for each,
   the window, `mults`, `nroots` and which states it is meant to carry —
   together with the union state count against the row-count floor.
2. **Converge the spec's anchor calculation first**: the narrow window
   holding the ground state and the lowest excited states. Its converged
   `.gbw` is what every later calculation in the spec reseeds from
   (CLAUDE.md: never solve from a fresh guess when converged orbitals
   exist). Four readbacks before believing anything.
3. Escalate per the full ladder; one change per attempt, within whichever
   calculation is being worked.
4. **Then run the spec's remaining narrow calculations**, each reseeded from
   the anchor, each carrying the ground state (or referenced to it through
   absolute energies, disclosed). Readbacks apply to every one of them —
   a narrow window is not exempt, and drift is *easier* to miss in a small
   average because fewer states constrain the orbitals.
5. Once converged + readbacks pass: SC-NEVPT2 (this arm's target metric —
   PC-NEVPT2 optional, not required for scoring).
6. **Compare against `sc_nevpt2.csv`** via ascending-energy pairing over the
   spec's **pooled** states (see above, including the narrowest-window
   selection rule; note every comparison as identity-unconfirmed) and
   decide: close enough → `converged`; residual pattern points at a
   specific, ladder-supported fix → one more attempt, logged as
   reference-informed; residual survives a structurally sound run → stop,
   record as measured (the "stopping point" rule above).
7. Use the full attempt budget (`max_attempts = 8`, **per calculation** —
   see the specs section); give-up conditions per CLAUDE.md apply as written
   (divergence across unchanged-setup attempts, >30 eV implausible energy,
   same diagnosis 3x with nothing helping, attempt 8 reached). A give-up
   condition firing on **one** calculation closes that calculation, not the
   spec: the other windows are separate chemistry and are judged on their
   own evidence.

## Recording: one `verdict.md` per spec

`runs/<mol_id>/verdict.md` — required, not optional, for every spec
(`<csv_name>` and any `<csv_name>__sNN`): active-space grounding (citation
or disclosed chemical intuition) and why it was judged analogous; if this
spec is a revised hypothesis, the structural reason the prior spec was
opened against; every attempt's diagnosis/action/reasoning, tagged as
ordinary-ladder or reference-informed; readback results at convergence;
final ascending-energy-paired comparison against `sc_nevpt2.csv`, explicitly
marked identity-unconfirmed, with computed vs. reference energies and
residuals; final outcome (`converged` / `needs_review`) with the reasoning
for stopping there. Also append each attempt to `logs/decisions.csv` — the
verdict is the narrative record, the CSV is the machine-readable trail, and
the verdict is what governs. Where a molecule opened more than one spec,
keep a short rollup note in the *last* spec's `verdict.md` explaining which
spec's result was reported and why.

## Rolling results

Append to `logs/results.csv` per finished spec:
`mol_id, spec, protocol, calc, calc_window, pairing_rank, computed_state_label,
ci_character, mult, method, computed_eV, sc_nevpt2_eV, residual_eV,
identity_confidence, grounding_type, grounded_in, outcome`. **`protocol`,
`calc` and `calc_window` are new** (2026-08-25, with the narrow-average
protocol): `calc` names which of the spec's calculations the scored state
was taken from, `calc_window` its `(nel,norb)` / mults / `nroots`. Without
them the narrowest-window selection rule is unauditable — a reader could not
tell a state taken from its intended narrow window from one taken from a
wider calculation because that one happened to score better, which is
exactly the silent-selection failure the rule exists to prevent.

`protocol` is `pooled_v1` or `narrow_v2` and exists because **the two are
not comparable and must never be aggregated together.** A `pooled_v1` row's
orbitals were optimised over a 6–19-root average; a `narrow_v2` row's over
2–5. Pooling them into one mean residual would report a protocol difference
as a chemistry result — the very confusion that produced the wrong diagnosis
this change came from.
`computed_state_label`/`ci_character`
describe the **computed** state as read from its own CASSCF/NEVPT2 output —
never sourced from the reference, which has none. `identity_confidence` is
always `unconfirmed` for a matched pair here (ascending-order pairing, no
character to verify against) — say so explicitly rather than leaving the
column looking like an ordinary character-matched result. Fill it in as
specs finish, not at the end. Mark `NOT_COMPUTED` reference rows and dropped
extra computed states explicitly rather than omitting them silently.

## Resuming after a wake-up

1. Read this file, then `logs/mol_index.csv` (build per Step 0 if absent)
   and `energies/specs.csv` for each molecule's `n_specs` cap. (It lived at
   the repo root until 2026-08-25 — if a stale absolute path to
   `/anvil/projects/x-phy250069/Claude/specs.csv` turns up anywhere, it is
   the old location, not a second file.)
2. Find the first `csv_name` alphabetically with no molecule-level final
   outcome in `logs/results.csv`. **A molecule whose only rows are
   `protocol == pooled_v1` does NOT count as finished** — those were run
   under the superseded wide-average protocol (see "Disposition of the
   `pooled_v1` results" below) and are pending re-run. List
   `molecules/<csv_name>*.json` / `runs/<csv_name>*` to see which specs
   actually exist on disk
   (`<csv_name>`, `<csv_name>__s01`, ...) and pick up the highest-numbered
   one with no final outcome of its own — `specs.csv` gives the *cap* on how
   many may exist, not a record of how many currently do.
3. **Verify that outcome was earned** before accepting it: for a spec,
   `attempt == 8` in its `state.json`, or its verdict names a fired give-up
   condition, or a structurally sound run with a recorded, deliberate
   stopping decision. A `converged`/`needs_review` written early with no
   cited reason isn't finished — reopen and keep attempting. For a
   molecule, a `needs_review` is only earned once every opened spec (up to
   its row-count cap) is itself finished — see "specs" above.
4. Continue the run loop from there; don't restart a legitimately finished
   spec, open a new spec past the cap, or reset an in-progress attempt
   counter.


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

`mcrpa_classify.py`, `diffuse.py` and `score.py` in this directory already
implement several of these correctly — the RPA/TDA tag distinction, diffuseness
by Gaussian exponent rather than basis-function index, and referencing every
block to the same ground state. Extend them rather than writing new ones.
