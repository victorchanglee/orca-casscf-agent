# TASK: Replicate QUESTDB CASSCF / SC-NEVPT2 references

**Read this file first on every resume, including after every wake-up.** It
is the persistent objective; current progress lives in `runs/` and the logs
below, not here.

## Start here — four things, before touching a molecule

A previous run of this arm needed human intervention on every one of these.
None is optional and all are cheap.

1. **Open `logs/questdb_sc_nevpt2_reference.csv`** — 558 rows, one per
   published SC-NEVPT2 reference state, carrying the controls to realise, the
   target value, and the reference's own valence/Rydberg, `%T1` and
   oscillator-strength labels. It is the only data file you need.
   **Do not build a classifier for anything already in that file** — the
   previous run reconstructed all three by inference and got Rydberg wrong
   twice. (The paper itself, `questdb/ct5c00975.md`, is greppable and explains
   how those labels were derived — read it only if you need to question one.)
2. **The target is the published `SC-NEVPT2` value. Not the TBE.** See
   Objective.
3. **Read the ladder-scope table** in "Controlled replication" below. The
   active space and state-average are controls; rules **E and G do not apply**
   even though rule G will look like it does.
4. **Use `qtools/`** — `score.py` to write any value, `decide.py` to record
   any decision, `readback.py` before believing any run. They exist because
   hand-rolled equivalents produced false verdicts.

## Objective

Reproduce QUESTDB's CASSCF and SC-NEVPT2 vertical transition energies
(`questdb/ct5c00975.md` + SI, per-molecule tables in `questdb/cas/`)
using this project's own ORCA pipeline (`code/casscf_agent`, `templates/`,
`site/`).

**This is a REPLICATION arm. The target is QUESTDB's own published
`SC-NEVPT2` value for each state, in `logs/questdb_sc_nevpt2_reference.csv`.
Nothing else.**

- **`SC-NEVPT2` is the metric.** A spec succeeds or fails on whether it
  reproduces that number.
- **`SA-CASSCF` is the intermediate**, worth recording because it is the
  wavefunction NEVPT2 is built on and because a CASSCF-only discrepancy that
  collapses under NEVPT2 is diagnostic — but it is not the objective.
- **TBE is NOT a scoring target.** The TBEs in `quest_json` are the
  high-accuracy benchmark (CCSDTQ/FCI-quality) that QUESTDB itself is
  measured against. Reproducing QUESTDB's SC-NEVPT2 means landing on *their*
  number, including wherever their number is far from the TBE — the residual
  against TBE says something about NEVPT2 as a method, which is not this
  arm's question. Don't chase it, don't report it as progress, and never let
  it influence which computed root gets matched.
- The reference's own `V_R`, `pct_T1_CC3` and `f_osc` labels are columns in
  that same file and are what states are IDENTIFIED by (see Data).

## Controlled replication, not chemistry judgment

Read `/anvil/projects/x-phy250069/Claude/CLAUDE.md` first — same escalation
ladder, four readbacks, "never guess ORCA syntax," resource-sizing rules.
One difference:

- Active space, state-average (roots/irrep), and multiplicity are **given**
  per spec in `logs/questdb_sc_nevpt2_reference.csv` — build the input that
  *realises* the stated space, don't size a new one (CLAUDE.md's
  "Answers versus controls": these are controls, not decisions).
- **Never resize the space or roots — for ANY reason, not just convergence.**
  A published spec that won't produce its state at the size given is a
  `not_reproduced` finding, not a cue to enlarge it.

  Which CLAUDE.md ladder rules apply here, by letter — this list is
  exhaustive, and "my situation is a different category" is not an exemption:

  | rule | here | why |
  | --- | --- | --- |
  | **A** SLURM/resources | **yes** | changes no chemistry |
  | **B** SCF convergence keywords | **yes** | changes no chemistry |
  | **C** converger / `orbstep` / `maxiter` | **yes** | changes no chemistry |
  | **D** orbital rotation, guess ordering, natural orbitals, AVAS | **yes** — this is the main tool | it changes *which* orbitals fill the stated window, which is exactly the job |
  | **E** expand `norb`/`nroots` on NOON or root-gap evidence | **NO** | resizes a control |
  | **F** literature cross-check | n/a | the reference *is* the control |
  | **G** Rydberg: extend `norb` ≥5, add roots, MCRPA probe | **NO for the extension** | resizes a control. The probe itself is fine — see below |
  | **H** declare converged | yes | |

  **Rule G is the trap, and it cost this arm real work.** It does not present
  itself as resizing — it presents as *coverage*, a different category from
  rule E's "the space is clipping correlation" — and its action is nonetheless
  to extend `norb` by ≥5 and add roots. That is out of scope here.
  CLAUDE.md's own rule G now says so in its "where a recipe already exists"
  paragraph: a source that states the space and state-average **already
  reached the state at that size**, so the job is to realise it, not enlarge
  it. Running G's MCRPA probe to *identify* an acceptor orbital is fine and
  often useful — what is forbidden is acting on it by growing the space.
  Rotate the identified orbital in at the published size instead (rule D).
- Symmetry (`! UseSym`) is on for essentially every spec (tables are
  per-irrep). AVAS can't combine with symmetry, so use the
  natural-orbitals-under-symmetry route (rule D) to land the per-irrep
  frontier, and derive `nel` from the per-irrep counts via CLAUDE.md's
  `nel`-derivation algorithm — cross-check against the run's own per-irrep
  readback (`published_nel.json` is referenced in older notes but does not
  exist; see Data).
- Declare every matched control (basis, geometry, point group) in the
  sidecar/verdict; cite `ct5c00975.md`/`_si_001.md` (greppable conversions;
  the PDFs are not in the repo).
  Don't dress a matched control up as independent chemistry reasoning.
- Keep this entirely inside `questdb/` — don't let it touch the main
  project's `molecules/`/`runs/`.

### When the published window doesn't contain the published state

This happens constantly and it has exactly one correct reading, which is the
opposite of the instinctive one.

**The reference computed that state, in that space, with that state-average.**
That is what the table records. So if your run of the same spec returns a
window that steps past the target with nothing at it — the "wide empty
bracket" CLAUDE.md describes — the space is *not* too small. **Your window
holds the wrong orbitals.** Widening it produces a number from a different
calculation that happens to land nearby, and buries the actual defect.

Diagnose it as a rule-D problem and use rule-D tools at the published size:

1. Swap the guess ordering — energy-ordered SCF `.gbw` ↔ occupation-ordered
   MP2 natural orbitals. This is the only lever on the per-irrep distribution
   under `! UseSym`, and it repairs exactly these symptoms.
2. Natural orbitals under symmetry, so the wanted orbitals land at the gap.
3. Within-irrep rotation from a converged `.gbw`, to bring a specific
   identified orbital into the window in place of a spectator.
4. If a rule-G MCRPA probe named a diffuse acceptor, rotate *that* orbital in
   — don't extend to swallow it.

If all of those are spent at the published size, the outcome is
`not_reproduced` with the levers listed. That is a real finding and TASK.md
prefers it to a number obtained from a different space.

## Data

**`logs/questdb_sc_nevpt2_reference.csv` is the only data file you need.**
One row per published SC-NEVPT2 reference state — 558 rows, the arm's entire
scope. `mol_id` joins straight to `runs/<mol_id>/` and `benchmark_results.csv`.

| column | use |
| --- | --- |
| `mol_id` | spec id — joins to `runs/<mol_id>/` and `benchmark_results.csv` |
| `molecule` | canonical molecule name (a spec id minus its `__sNN`) |
| `spec` | the `sNN` suffix on its own |
| `geometry` | the `.xyz` this spec uses |
| `point_group_labels` | irrep names, in the order `active_space`/`state_average` use |
| `mult` | multiplicity — **control** |
| `active_space` | orbitals per irrep — **control** to realise |
| `state_average` | roots per irrep — **control** to realise |
| `state_label` | the reference's state name, e.g. `1A1(n_3py)_rydberg` |
| `published_sc_nevpt2_eV` | **THE TARGET** |
| `published_sa_casscf_eV` | the intermediate (see Objective) |
| `quest_state` | the same state as the paper writes it, e.g. `^1B_2` |
| `V_R` | **V**alence / **R**ydberg / **M**ixed — authoritative; never infer it from the state label |
| `type` | transition character (`npi`, `n3s`, `ppi`, …) |
| `pct_T1_CC3` | double-excitation metric. **Genuine double = < 50**, partial 50–80 — this is what a `_double` label means |
| `f_osc` | oscillator strength — bright vs dark, without deriving it from ORCA transition dipoles |
| `quest_join` | whether the five identification columns above (`quest_state` … `f_osc`) are trustworthy for this row |

**Row count: 558, corrected 2026-09-04 by audit.** This file previously said 551, which is
what commit `daf0dc8` holds. The working copy has since gained **7** rows -- `benzene__s00`,
`borole__s00/s01`, `cucl__s14/s16`, `cyclopropenethione__s04/s05` -- with no rows removed and
no `published_sc_nevpt2_eV` changed on any existing key (diffed against that commit). The
denominator for headline progress is the file, not this sentence; recount rather than quote it.

**Check `quest_join` before relying on `quest_state`/`V_R`/`type`/`pct_T1_CC3`/`f_osc`.** 486 rows
are `sc_nevpt2_value` (matched); the rest carry blank labels that must not be
read as data — 46 `no_quest_row`, 2 `AMBIGUOUS_2_candidates` (both ScF), and
17 `molecule_absent_from_quest_json` (`c2`, `c2h`, `c3`, `criegee`,
`streptocyanine`), whose states have to be identified from the run itself.

Workload by the reference's own labels: **315 valence, 121 Rydberg, 14 mixed,
101 unlabelled.**

### The reference's Rydberg construction

Worth knowing because it is much cheaper than rule G's, and it is the spec you
are realising. Successive Rydberg states of one symmetry add **one orbital of
that irrep and one root**, so the target is the *highest* root of its block:

```
2Σ+(σ*,3s)   (4,1,1,0) SA(3,0,0,0)      2Σ+(σ*,3dz2) (6,1,1,0) SA(5,0,0,0)
2Σ+(σ*,3pz)  (5,1,1,0) SA(4,0,0,0)      2Σ+(σ*,3p'z) (7,1,1,0) SA(6,0,0,0)
```

### Provenance — you should not need to open these

`questdb/` (the doubled path `questdb/questdb/` is correct) holds the sources
the CSV was built from: `cas/json/*_mrpt.json` (the controls and target
values, 87 molecules), `quest_json/{MAIN,RAD,CHROM,BIO,TM}/*.json` (1489
per-state records), `structures/*.xyz` (197 geometries, 106 of them outside
this arm), and the paper `ct5c00975.md` + `_si_001.md` as greppable text (the
PDFs are not in the repo). Regenerate the CSV only if `benchmark_results.csv`
gains reference rows; the sources are static. `published_nel.json` is cited in
older notes and **does not exist** — derive `nel` per CLAUDE.md and check it
against the run's own readback.

## Setup — already done, see `SETUP.md`

**`mol_id` = `<canonical_name>__s<NN>`**, sorting alphabetically with specs
grouped under their molecule.

**The queue is `logs/spec_index.csv`, not a directory glob.** 556 specs over
86 molecules. `molecules/*.xyz` agrees with it exactly, but did not before —
19 stray `.xyz` from earlier exploratory runs sat in the queue path with no
spec, and a glob would have spent budget on them (now in
`molecules_not_specs/`).

Everything else — symlinks, index construction, and the `molecules/` layout
including the 27 repaired geometries that must not be regenerated — is in
`SETUP.md`.

## Per-spec sidecar

All fields below are **controls copied from the reference**, not decisions:

- `charge`/geometry: from the `.xyz` file itself.
- `mults`, per-irrep `nroots`: from the spec's `State-average` tuple.
- `norb`/irrep + derived `nel`: from the `Active space` tuple via CLAUDE.md's
  symmetry `nel`-derivation, cross-checked against the run's own readback.
- `basis`: confirm from the PDF/SI which basis backs the CASSCF/CASPT2/NEVPT2
  columns specifically (don't assume it matches the TBE columns' basis).
- `expected_active_elements` (required): atoms implied by the state's
  character label (e.g. `n,pi*`) plus ordinary chemical reasoning.
- `grounding_type: "questdb_replication"`, `grounded_in: []`, notes naming
  the reference row(s) reproduced — this isn't `literature` or
  `chemical_intuition`, say so explicitly rather than leaving it blank.
- `PointGroup` override if detection is unreliable — check against what the
  table's irrep labels imply.

## Run loop

**The unit of work is the SPEC, not the molecule.** Every `mol_id` *is* a spec
— `<canonical_name>__s<NN>`, always, with no unsplit case — and the spec is
what owns a `runs/<mol_id>/` directory, a `state.json`, an attempt budget and
a `verdict.md`. The list is **556 specs over 86 molecules** (1 to 19 specs per
molecule, mean 6.5). "86 molecules" is the chemistry; **556 is the workload**.

Molecules matter for two things only, and neither makes them the work unit:
ordering (`mol_id` sorts alphabetically, so specs group under their molecule
naturally) and shared orbitals (specs of one molecule can seed from each
other's `.gbw`, and a `guess_*` probe is usually built once per molecule and
reused).

**Several specs may be in flight at once. DECISIONS are still taken one spec
at a time.** Concurrency is granted on the scheduler, never on the judgement —
which is the thing this task actually produces. Work specs in `mol_id` order.
Per spec:

1. Render + submit, wait (CLAUDE.md's normal loop).
2. Four readbacks before believing anything (HF-energy gate, ground CI
   weight, per-irrep space counts vs. the spec's table, index/composition
   sanity).
3. Convergence **or space or coverage** problems: escalation ladder **rules
   A–D only**. Not E, not G's extension — see the scope table in "Controlled
   replication", and read "When the published window doesn't contain the
   published state" before concluding a window is too small. One change per
   attempt.
4. **Use the full 8-attempt budget — don't move on early.** A spec is
   finished only when it (a) converges + passes readbacks, (b) attempt 8 has
   genuinely run and failed, or (c) a CLAUDE.md give-up condition has
   *explicitly fired* (divergence/oscillation across unchanged-setup
   attempts, a >30 eV implausible energy, same diagnosis 3x with nothing
   helping, or corruption/infra failure). "This one looks hard" at attempt 3
   is not a stopping condition — check `attempt` in `state.json` before
   writing any final outcome; if it's <8 and no give-up condition is named,
   the spec isn't done, go back and keep attempting.
5. On genuine attempt-8 exhaustion: mark `not_reproduced` with the specific
   failure mode, then move on.
6. Once CASSCF converges + passes readbacks: run **SC-NEVPT2 only** (matches
   the objective above — PC-NEVPT2 is out of scope for this sweep, don't
   compute it). One NEVPT2 attempt per spec, off the converged CASSCF
   `.gbw`.

Periodically re-read CLAUDE.md's ladder and grep `manual/orca/text/` before
guessing at a fix; cite manual sections in the verdict.

## Recording: one `verdict.md` per spec

`runs/<mol_id>/verdict.md`, not just a `logs/decisions.csv` row. Include:
spec definition (active space/state-average/mult, source rows); every
matched control and why; attempt-by-attempt diagnosis/action/reasoning;
readback results at convergence; final outcome (`reproduced` /
`not_reproduced` / `needs_review`) with computed vs. QUESTDB-published
`SC-NEVPT2` and the residual against it — pairing reference states by
character/irrep (CLAUDE.md's "Scoring a finished sweep"), never energy
order. Report the `SA-CASSCF` residual alongside as the intermediate; do not
report a TBE residual as an outcome. Still append
each attempt to `logs/decisions.csv` too — verdict is the narrative, CSV is
the machine-readable trail.

## Rolling benchmark

Append to `logs/benchmark_results.csv` per scored state once a spec reaches
a final outcome: `mol_id, spec, state_label, method, computed_eV,
questdb_published_eV, tbe_eV, residual_vs_questdb, residual_vs_tbe, outcome`.
Fill it in as specs finish, not at the end.

`residual_vs_questdb` on the `SC-NEVPT2` rows is the sweep's result. The
`tbe_eV`/`residual_vs_tbe` columns are kept for provenance only — they are
already populated on ~430 rows from before the scope was narrowed — but they
are not a target, are not to be filled in for new rows, and progress is
never quoted from them. **Headline progress = scored `SC-NEVPT2` rows over
558 references.**

Write values through `qtools/score.py`, never a hand-written loop: it keys on
`(mol_id, state_label, method)` — all three — and refuses to attach one
computed value to two different reference states, which a `(mol_id, method)`
key silently did once. Record decisions through `qtools/decide.py`, which
writes `verdict.md` **and** `decisions.csv` or raises; writing them as two
steps has drifted twice.

When classifying a reference state — Rydberg? double? bright? — read
the CSV's `V_R`, `pct_T1_CC3` and `f_osc` rather than inferring from the label or
from ORCA output. See Data.

## Resuming after a wake-up

1. Read this file, then `logs/spec_index.csv` (if absent, build it per
   `SETUP.md` — but it should be there).
2. Find the first `mol_id` alphabetically with no final outcome in its own
   `runs/<mol_id>/verdict.md`. Every `mol_id` is a spec, so there is one
   `verdict.md` per spec and never a molecule-level one — do not look for
   `runs/<molecule>/`, it does not exist.
3. **Verify that outcome was earned** before accepting it: `attempt == 8` in
   `state.json`, or the verdict names a fired give-up condition (see Run
   loop step 4). A `not_reproduced`/`needs_review` written early with no
   cited condition isn't finished — reopen and keep attempting.
4. Continue the run loop from there; don't restart a legitimately finished
   spec or reset an in-progress attempt counter.

## Failure modes this arm has already paid for

Each of these cost real time in a previous run and each has a cheap check.
They are listed because none was obvious in advance and all are recurrences
waiting to happen.

**Tooling, not chemistry, is where the false verdicts came from.** Every
wrong conclusion in the previous run traced to throwaway Python, never to a
CASSCF mistake:

- A Rydberg classifier built from state-label regexes was wrong **twice** in
  opposite directions — first matching the `3S` in `3Sigma` (a multiplicity
  prefix read as a 3s orbital), then excluding arrow notation like
  `(pi*->3s)`. **Never use a classifier before running it against one
  known-pass and one known-fail case.** And here, don't build one at all:
  the reference CSV gives `V_R` directly.
- A scoring loop keyed on `(mol_id, method)` silently wrote one computed
  value onto a *different* state of the same molecule, because the
  "don't overwrite" guard redirected it to whichever row was empty. Use
  `qtools/score.py`, which keys on `(mol_id, state_label, method)` and
  refuses double-pairing.
- `verdict.md` and `decisions.csv` drifted apart in **both** directions across
  the run. Use `qtools/decide.py`, which writes both or raises.

**Check the total energy of every guess before seeding from it.** One
`guess_sym` SCF had collapsed to **+13.05 Eh** for a molecule whose HF energy
is −114 Eh, while printing `SCF CONVERGED` and `ORCA TERMINATED NORMALLY`.
Orbital and electron counts cannot see this; only the energy can. Three more
guess probes had *aborted* yet still left a `.gbw` on disk that `%moinp` read
silently.

**Prefer `best_converged_gbw` over the latest attempt.** A batch reopen
replaced converged, correlating runs with worse ones on 35 specs — the
signature was CI weights of 0.84–0.96 being replaced by 0.996–0.99998, i.e.
non-correlating single determinants. Compare attempts only at identical
`nel`/`norb`/`nroots`.

**Read every attempt, not just the newest.** Two specs were classed as
coverage failures from `attempt_01` when `attempt_02` already contained the
target. A verdict computed from one attempt describes that attempt, not the
spec.

**A killed job leaves a directory with an input and no `JOB_FINISHED`.**
After any mass cancellation, treat those as *not run* — their `.out` files are
partial and will parse into plausible-looking nonsense.

**Identification, in order of strength**, since energy proximity is the thing
to avoid: degeneracy across subgroup blocks (a Π/Δ term *must* return equal
energies, and a rank mismatch between the two components means the space is
wrong); the reference's own `V_R`/`pct_T1_CC3`/`f_osc` from the CSV; excitation rank
from the dominant CI configuration; acceptor diffuseness via
`qtools/diffuse_score.py` (calibrated at ~19× valence/Rydberg separation);
transition-dipole polarisation. **A CI configuration position maps to an MO
only if you verify it** — check that the `N(occ)` list reproduces the molden
occupations of the active window in order, per run; it does not always hold.
