# HANDOFF — QUESTDB replication arm

Written 2026-09-03 ~08:55 EDT, at the end of a supervised session, ahead of a
machine restart. **Submissions are PAUSED and the recurring wake-ups are
cancelled.** Read `TASK.md` in full first — this file is session state, not the
objective, and it goes stale. `TASK.md` does not.

## Where the sweep stands

**276 scored SC-NEVPT2 rows of 551.** Median |residual| 7.6 meV; 202 of 276
within 50 meV of the published value. Nothing is buffered anywhere: every value
went through `qtools/score.py` and every decision through `qtools/decide.py`,
both of which write their two destinations or raise.

## Do these three things before resuming

1. **Re-read `TASK.md` from the file**, then CLAUDE.md's ladder, four readbacks
   and scoring section. Do not work from this file's summary of them.
2. **Deal with the jobs that were in flight** — see below. They will have been
   killed by the restart.
3. **Only then** resume the run loop. Submissions were paused deliberately, not
   because the queue ran dry.

## The five jobs that were running when submissions stopped

Each was killed by the restart, so each directory has an input and **no
`JOB_FINISHED` sentinel**. TASK.md's rule applies without exception: treat them
as **NOT RUN** — the partial `.out` files parse into plausible-looking nonsense —
and resubmit under **rule A with the attempt counter UNCHANGED**, because an
infrastructure failure means the run was never performed.

| spec | attempt | elapsed | what it was testing |
| --- | --- | --- | --- |
| `vinyl__s04` | 2 | 5:57 | (see its own verdict) |
| `vinyl__s06` | 5 | 1:25 | symmetry-off route after all three guesses were measured to miss the published 10/4 per-irrep split |
| `tetrazine__s06` | 4 | 3:07 | `MaxRot 0.05` against a limit cycle under pinned SuperCI_PT |
| `tetrazine__s02` | 3 | 2:00 | both convergers pinned after 484/498 updates were DIIS |
| `tetrazine__s01` | 3 | 0:06 | `MaxRot 0.05`, same diagnosis as s06 |

**Every one of them has an acceptance condition written into its `verdict.md`
BEFORE the job ran.** Score the resubmitted run against that condition as
written, not against a fresh one — and if a clause fails, say so rather than
rewriting it. (One clause was legitimately overruled this session, on
`sco__s02`; the verdict records why, and that reasoning is the model to follow —
state the overrule, don't silently drop the clause.)

## 39 specs sit at `status: running` with no live job

All of them have a `JOB_FINISHED` sentinel and a written verdict — they are
**idle, not lost**. The status field is stale bookkeeping from harvests that
recorded facts without flipping it. Each one's `verdict.md` says what its next
action is. Do not mistake the count for a backlog of crashed jobs; the tick's
first step (scan for a MISSING sentinel) distinguishes them, and it currently
reports zero.

## What this session established — transferable, confirmed on multiple molecules

These are the things worth not rediscovering. Each is recorded in full in the
verdicts of the specs named.

- **The frozen-core column.** The source tables publish SC-NEVPT2 under two core
  conventions; the CSV takes the LARGER core, ORCA's default gives the smaller.
  `FrozenCore FC_EWIN` + `PTSettings EWIN` reaches it — but **ORCA caps the
  frozen core at `n_internal − 1`**, measured on four molecules (ScH, ZnH, ScO,
  ScS). Where the published core equals `n_internal` it is unreachable; declare
  and bound the shortfall from the spec's own core progression rather than
  hiding it. `sco__s03`, `scs__s07`.
- **EWIN bounds must be SCANNED and the count VERIFIED**, never computed. ORCA
  selects on `sa-casscf orbital energies` that the printed `ORBITAL ENERGIES`
  table does not reproduce. Three bounds went wrong this way before the
  procedure was fixed.
- **`bweight` equal-per-state weighting.** ORCA weights multiplicity BLOCKS
  equally; an unbalanced split gives roots unequal weight. `bweight` matching the
  root counts restores equal-per-state and recovered 84 / 166 / 203 meV on ScH,
  ScF, ScO. Balanced splits reproduce without it.
- **The DIIS stall.** ORCA hands the orbital update to DIIS at macro 15 on
  `SwitchIter 15`, *irrespective of the gradient*. Pin **both** `orbstep
  SuperCI_PT` and `switchstep SuperCI_PT` — setting one silently leaves the other
  at its default. Repaired six times this session.
- **Diagnose from the `Orbital Update [...]` TAGS, not from grepping "DIIS"** —
  the CI solver prints its own DIIS lines, and a bare grep reads like a converger
  revert when 498 of 498 updates were SuperCI(PT). `tetrazine__s06`.
- **Stall vs slow descent is decided by WHERE the gradient minimum sits.**
  Minimum at the LAST macro with a tight tail = still descending, raise
  `casscf_maxiter` (`sco__s02` att 5 → converged in 66 more macros). Minimum
  mid-run with a wide swinging tail = limit cycle, change the converger or cap
  `MaxRot`. The final ‖g‖ alone ranks these wrong.
- **Active-space drift after a rotation.** A within-irrep rotation can engage,
  improve the energy, and have its orbital rotated straight back out — invisible
  to every energy-based check. Cure is manual 3.13's `orbstep SuperCI` +
  `switchstep DIIS` + `ShiftUp 2.0` + `ShiftDn 2.0`. Held on `sco__s00`; note
  the cured ground came out 50 mEh HIGHER, opposite to the direction CLAUDE.md
  records for the AVAS case.

## Two tooling fixes made this session — keep them

- `qtools/sa_match.py` exempted the prepended ground block from the root sum
  while still comparing against the published TOTAL, manufacturing 19 false
  deviations. Fixed to sum over all blocks; self-test extended with a known-pass
  and a known-fail. Backup at `qtools/sa_match.py.bak_S241`.
- `orchestrator._build_input_context` now raises on a `rotate_pairs` entry that
  is not a `{orb1, orb2, angle}` mapping. A list-of-lists rendered as
  `rotate {,,90}` — a rotation with no orbital indices, silently. Backup at
  `code/casscf_agent/orchestrator.py.bak_S241`.

## Specs closed since the last audit, and why they are closed

`scs__s07` reproduced (−0.0040) and `sco__s02` reproduced (−0.0270) at attempts
3 and 6. `sco__s00` and `triazine__s06` closed `not_reproduced` at a **genuine
attempt 8** with eight distinct levers each, and their verdicts carry the lever
table and the one lever deliberately left (TRAH, with this arm's measured base
rate of 7 of 8 TRAH runs returning above the HF gate). Do not reopen those two
without a lever the tables do not already list.

## Queue state

The next unstarted specs in reverse `mol_id` order are `triazine__s10/s09/s08/s07`
and `tetrazine__s17…s10`, **all multiplicity 3 and all blocked** by
`submit_spec.py`'s ground-irrep guard — it refuses a spec above its molecule's
ground multiplicity until a converged run of that molecule prints a ground
irrep. That refusal is correct; the fix is to converge a ground-multiplicity
spec of the same molecule first, not to bypass the guard.

`tetrazine__s03` has a `verdict.md` and deliberately **no `state.json`** — it is
unclaimed. Its stage-1 identification run is shared with `tetrazine__s05`;
submitting it separately buys a byte-identical duplicate.
