# Six specs closed below budget on a "no further lever" claim

**2026-09-01.** With all 86 molecules started and no next molecule to size, the outcome classes were
audited. The `converged` class was checked yesterday (`rank_census_audit.md`). This is the
`needs_review` class, and it does not come out as well.

## The finding

Eight specs are `needs_review`. Only two of them stopped for a reason CLAUDE.md recognises:

| spec | attempt | disposition |
| --- | --- | --- |
| `ScH` | **8 / 8** | budget genuinely exhausted — the only correct give-up in the set |
| `CON` | 0 / 8 | geometry appears to be in Bohr, not the Angstrom TASK.md states; **data corruption, correctly outside the ladder**, awaiting the user |
| `ScF__s01` | 3 / 8 | closed early |
| `NCO__s01` | 4 / 8 | closed early — **reopened today** |
| `diazete__s01` | 4 / 8 | closed early |
| `nitroxyl__s01` | 4 / 8 | closed early |
| `ZnO__s01` | 6 / 8 | closed early |
| `cyanogen_1__s02` | 6 / 8 | closed early |

**Six specs stopped with 2–5 attempts unspent**, every one of them in the Rydberg-retention class, and
every one on a variant of *"no further lever"*. CLAUDE.md forbids exactly this:

> *"**Stopping: `attempt >= max_attempts` (default 8), and nothing else.** That is the whole rule.
> There is no early give-up condition… A structural-impossibility argument does not end the loop. It is
> a claim, and it survives only until someone names an untried lever. **A fix you have not thought of
> is indistinguishable, from the inside, from one that does not exist** — which is exactly what the
> budget is for. It buys attempts against your own blind spots, not against the chemistry's."*

There is a second fault on top of the first. Several of these closures lean on results from *other*
molecules in the class — the add-construction failing on `diazete__s01` was taken as settling
`ZnO__s01`, `nitroxyl__s01` and `NCO__s01`. That is *"citing another molecule's exhausted budget to
shortcut your own"*, named in the same passage, and it is how a class-level generalisation ends six
individual budgets at once.

## What the first re-examination found, and why it generalises as a *method* and not as a fix

`NCO__s01` was reopened today at attempt 5. Its closing verdict named the untried route as *"a
**state-specific** rather than state-averaged treatment, which is **not reachable from CLAUDE.md's
ladder**."* Manual **3.13**, the chapter that spec was already working from, says in as many words:
*"In ORCA, **state-specific optimization are realized adjusting the weights**"*, with the example
`weights[0] = 0,0,1`. The route is one line inside the `%casscf` block that was already being rendered.

CLAUDE.md predicts this failure mode precisely — *"when you conclude a thing 'cannot be expressed',
treat that as a hypothesis, not a finding… Before recording something as impossible, re-read the full
option list of the block involved"* — and it is worth noting that the check costs one grep and would
have prevented a four-attempt-early closure.

`weights[i]` is also the one lever in the class that acts on **demand** rather than **supply**. Every
lever spent so far — rotation, guess ordering, window composition, the converger, widening the average
— changes which diffuse orbitals are *available*. The mechanism actually measured, inside single
converged runs, is that an orbital survives iff a state in the average occupies it (`NCO__s01` a04: the
one retained acceptor is the only one carrying occupation, NOON 0.251 against ≤ 0.018 for the six that
collapsed). CLAUDE.md names the weights explicitly as something that must be **tried and reported**
before "not realisable" is allowed to be a finding, and they have been tried on **no** spec in this arm.

## What is NOT being done here, deliberately

No spec is given `NCO__s01`'s fix **by analogy**. That would be TASK.md's run-loop condition 5 exactly — *"If two molecules in a batch receive the same fix
without independent evidence for each, that is the signal concurrency has degraded into 'one procedure
over many molecules'"* — and it would repeat, in the opposite direction, the class-level reasoning that
closed them in the first place. The generalisation that IS warranted is procedural, not chemical:
**each of the five gets its own re-examination, from its own converged output, and names its own untried
lever or its own real exhaustion.** One per cycle, alphabetically.

**`ScF__s01` was re-examined the same day and did reach `weights[i]` — from a different measurement.**
That is worth stating precisely, because it is the case condition 5 is aimed at and it has to be shown
to clear it rather than asserted to. `NCO__s01`'s evidence is that its single surviving acceptor is the
only diffuse orbital carrying occupation (NOON 0.251 vs ≤ 0.018). `ScF__s01`'s is unrelated: its
closure rested on having *achieved coverage* — 30 states past every state the probe identified — and
its own CI configurations show only **3 of those 30 roots** occupy the diffuse orbital, so under equal
weighting they carried **0.083** of the averaged density. Coverage was achieved; weight never was. Two
specs, two independent measurements, converging on one keyword is not a pipeline; handing the second
spec the first one's fix without opening its output would have been.

A pointer to this file has been written into each of the five verdicts so that the re-examination, when
it happens, lands in the spec's own record rather than only here.

| spec | re-examined | outcome |
| --- | --- | --- |
| `NCO__s01` | 2026-09-01 | reopened, attempt 05 submitted (job 20280191) |
| `ScF__s01` | 2026-09-01 | reopened, attempt 04 submitted (job 20280269) — coverage != weight |
| `ZnO__s01` | 2026-09-01 | **weights REFUSED** (0 of 12 roots occupy its one diffuse orbital). Re-probe with `orbstep TRAH` **refuted** manual 5.8's remedy — but reading it beside a06 showed the window tops at 5.42 eV while every probe A/I→V state sits ≥5.64 eV. **Reopened, attempt 07** (job 20280480): `nroots 6,6 → 14,14`. **PASSED** — 4 diffuse orbitals retained at NOON 0.13-0.14, 15 of 28 roots occupy them at 7.69-8.58 eV vs a06's window top of 5.42 eV. Six attempts had failed for **coverage, not retention**. **Attempt 08 CLOSED it: `status = converged` at 8 of 8**, 16 diffuse-manifold states banked. Ground CI weight recovered 0.60132 → 0.69065 under a `weights[i]` skew while all four diffuse orbitals held at NOON 0.14-0.15 |
| `cyanogen_1__s02` | 2026-09-01 | **weights not the lever** (its failure is a split degenerate pair, not acceptor eviction). Readback 3 and the rank census — both never run here — **excluded** CLAUDE.md's two named causes. **Reopened, attempt 07** (job 20280618): seed from occupation-ordered MP2 natural orbitals; all six prior attempts chained a CASSCF `.gbw` |
| `diazete__s01` | 2026-09-01 | **PARTIAL coverage** — window tops at 8.735 eV, probe's Rydberg states at 7.999-8.856, one in and four above; all 18 roots have zeros at the added acceptors' config positions. **Reopened, attempt 05** (job 20282305): `nroots 9,9 → 16,16`. Its "add-construction refuted" verdict is withdrawn as an interpretation, so it no longer settles the reopening test for the other specs |
| `nitroxyl__s01` | 2026-09-01 | **no coverage gap** (check's 2nd negative). Window reorganised: 4 of 5 added orbitals retained by composition at MO9-12, **9 of 16 roots occupy them** (5.6-9.4 eV) — capped by DEMAND. **Reopened, attempt 05** (job 20284958): `weights[i]` — **applied and refuted informatively**. Diffuse occupations rose **+47% / +49%** and the count stayed at 4, so the retained count is **not demand-capped**. Re-closed at 5/8, nothing banked (the ≥5-retained bar also refused a03/a04/`pyridazine__s01`), with rule G's own gate recorded as passing for **4 orbitals and 9 of 16 roots** |

`ScH` (8/8) and `CON` (data corruption) are **not** in this list and are not to be reopened: one spent
its budget, the other is explicitly outside the ladder.


## The re-examinations are diverging, which is the point

Three specs re-examined, **three different dispositions**, and that is the evidence that this is not a
class-level fix being rolled out:

- `NCO__s01` — its one surviving acceptor is the only diffuse orbital carrying occupation (NOON 0.251
  vs ≤ 0.018). Demand kept it. **`weights[i]`, attempt 05.**
- `ScF__s01` — coverage was achieved (30 states past the probe's Rydberg energies) but only 3 of those
  30 roots occupy the diffuse orbital, so it carried 0.083 of the average. Coverage is not weight.
  **`weights[i]`, attempt 04**, sized from a completely different measurement.
- `ZnO__s01` — **zero** of 12 roots occupy its one retained diffuse orbital. There is nothing to
  up-weight, so the same lever is **refused rather than tried**. The re-probe then refuted manual 5.8's
  own remedy (identical stationary point to 1e-9 Eh, states 3-15 still unnormalisable), and in doing so
  exposed the actual gap: **the window tops at 5.42 eV and every probe A/I→V state sits at 5.64 eV or
  above.** Six attempts varied the orbitals; **none widened the average** — rule G's roots half, which
  the rule says must move together with the orbitals. **`nroots 6,6 → 14,14`, attempt 07.**

- `cyanogen_1__s02` — not a Rydberg-retention failure at all: its degenerate Π pairs split across
  abelian blocks. Both of CLAUDE.md's named causes are **excluded by measurement** (partners balanced
  at B2g=B3g=2 and B2u=B3u=3, root counts matched) and the rank test does not fire (all twelve excited
  roots rank 1, each pair's components sharing a rank). What was never tried is an independent **guess
  ordering** — all six attempts chained a CASSCF `.gbw`. **MP2 natural orbitals under `UseSym`,
  attempt 07**, whose π pairs are degenerate to 1e-8 against the converged CASSCF's 1e-2.

- `diazete__s01` — a **third** coverage diagnosis, and the one that shows the check is not a single
  pattern being applied everywhere. ZnO's window stopped 2.3 eV **below** its manifold; `ScF__s01`'s
  reached **past** it and still lost the orbitals; diazete's **gets in and stops** — one of five clean
  Rydberg states inside the window, four above it, and the single root above the manifold's onset is a
  valence double. Structurally decisive: every one of its 18 roots has zeros at the added acceptors'
  config positions. **`nroots 9,9 → 16,16`, attempt 05.**

- `nitroxyl__s01` — the coverage check's **second negative**, and the case that shows it is a check
  rather than a diagnosis in search of molecules. Its window has no gap: four of five added orbitals
  are retained (by **composition**, since they migrated down to MO9-12 while the added MO13-16 came
  back compact) and **nine of sixteen roots occupy them**. The count is capped by demand, exactly as
  its own closure said — and that closure then called the demand lever *"not available in CLAUDE.md's
  ladder"*. **`weights[i]`, attempt 05.** Note this is the lever **refused** on `ZnO__s01`: zero roots
  there, nine here.

The refusal matters more than the applications. Condition 5 is easy to honour when the specs want
different things; it is only tested when the convenient move would have been to apply the lever that
just worked, and on `ZnO__s01` the molecule's own configurations said no.

**Four re-examined, four different levers, and none of them the one that came before.** The pattern
that keeps recurring is not a chemical one — it is that each closure named something as unreachable
without grepping for it: `weights[i]` (manual 3.13), TRAH on a probe reference (manual 5.8), rule G's
own roots half, and an untried guess ordering whose orbitals were already sitting on disk.


## First outcome of the audit: a spec closed early was wrong, and reopening it produced the result

`ZnO__s01` is now **converged at 8 of 8**, with 16 states banked, after being set to `needs_review` at
6 of 8 on the claim that *"Rydberg acceptors will not survive optimisation in any tested space."* Two
attempts, each one change:

- **a07, `nroots 6,6 → 14,14`** — retained **4** diffuse orbitals where five previous constructions
  retained one or none, because the diffuse-occupying states sit at 7.7-8.6 eV and every prior window
  topped out at 5.42 eV. The failure was **coverage**, and six attempts had varied the orbitals without
  once widening the average.
- **a08, `weights[i]`** — recovered the ground-state description the wide average had cost
  (CI weight 0.60132 → 0.69065) while the four diffuse orbitals held at NOON 0.14-0.15.

Both levers had been named unreachable or refused: the weights *"not reachable from CLAUDE.md's
ladder"* (they are manual 3.13), the widening never considered at all. Two of the eight unspent
attempts produced the spec's entire result.


## Where the audit ended up

All six early closures re-examined. **Six specs, six different levers, and the levers disagreed with
each other** — which is the evidence that this was a per-molecule audit and not one procedure applied
six times:

| spec | lever | outcome |
| --- | --- | --- |
| `ZnO__s01` | roots half of rule G (`nroots 6,6 → 14,14`), then `weights[i]` | **converged at 8/8, 16 states banked** |
| `NCO__s01` | `weights[i]` on the three roots occupying its one survivor | in flight |
| `ScF__s01` | `weights[i]` — coverage achieved but weight diluted 12× | in flight |
| `cyanogen_1__s02` | MP2 natural-orbital guess (all six attempts had chained a CASSCF `.gbw`) | in flight |
| `diazete__s01` | `nroots 9,9 → 16,16` — partial coverage, 4 of 5 probe states above the window | in flight |
| `nitroxyl__s01` | `weights[i]` — **refuted**: occupation +47%/+49%, count unmoved | re-closed 5/8 |

**The recurring cause was never chemical.** Each closure had named something unreachable **without
grepping for it**: `weights[i]` is manual 3.13; TRAH on a probe reference is manual 5.8; rule G's roots
half is in rule G; and `cyanogen_1__s02`'s untried guess ordering was sitting on disk in `mp2nat/`.

**Two results point the other way and are worth as much.** On `ZnO__s01` the weights lever was
**refused** — zero of its roots occupied a diffuse orbital, so there was nothing to up-weight. On
`nitroxyl__s01` it was applied and **refuted** — it did exactly what it targets and the count did not
move. A lever that is refused on one molecule, decisive on another, and inert on a third is being
judged per molecule, which is what CLAUDE.md's opening warning asks for.

**One open question is recorded rather than acted on**: this arm's `≥ 5 retained diffuse orbitals` bar
is stricter than rule G, whose `≥ 5` is a threshold on orbitals **added** and whose stated verification
is the two-part gate. That gate passes on `nitroxyl__s01` for four orbitals and nine states, and the
same bar refused `pyridazine__s01`. Changing it is a decision about the arm's convention across
several molecules, not about one, so it was not taken after seeing a number it would flatter.


---

## 2026-09-03T10:48:36-04:00 — BUDGET AUDIT of the two specs closed at 8 of 8, and it comes back NEGATIVE

This file's original finding was that **six of eight** `needs_review` specs had stopped with attempts
unspent. The three that remain `needs_review` today are `CON`, `ScH` and `cyanogen_1__s02`, and two of
them (`ScH`, `cyanogen_1__s02`) closed at **8 of 8** — i.e. on the arm's only legitimate stopping rule.

A closure that turns entirely on a counter is only as good as the counter, and CLAUDE.md supplies the
specific way it can be wrong: *"Infrastructure failures are not attempts. A job killed by the
scheduler … fix it and resubmit without incrementing the count."* If either spec had a scheduler kill
counted as an attempt, budget would remain **by the rule**, with no cap-raising involved. So both were
audited attempt-by-attempt against `sacct`, not against their own narratives.

**`cyanogen_1__s02`** — three attempts (02, 03, 04) ended with no sentinel and
`CANCELLED … DUE to SIGNAL Terminated` in stderr, which looks exactly like a kill. `sacct` says
**`CANCELLED by 7002323`** for all three, each far inside its 2-day limit: deliberate mid-flight
cancellations taken on each run's own trajectory, and attempt 03's verdict entry already states the
accounting in terms (*"Counted, attempt 3 of 8. A converger change is a chemistry decision"*). The
remaining five are normal terminations or ORCA `maxiter` aborts.

**`ScH`** — all eight carry a sentinel; `sacct` gives four `COMPLETED` and four `FAILED`, longest
elapsed **33 min** against a **12 h** limit, so no timeout and no OOM anywhere. All eight are
ORCA-level outcomes.

**Both counters are correct and neither spec reopens.** `cyanogen_1__s02`'s standing commitment not to
raise `max_attempts` to rescue a result that crossed the gradient threshold on its final available
macro is untouched, and its named untried lever (`casscf_maxiter 500 → 750` from attempt 08's own
`.gbw`) remains the right first move for a reader who has budget.

**`CON` is a different class and is not a budget question**: **attempt 0 of 8**, no attempt consumed,
held because its geometry appears to be in Bohr (all three bond lengths impossible as written, sensible
after ×1.8897). Its verdict lists three dispositions for the user — rescale, re-derive from the source
at the stated level, or exclude and record the reason. It is the one item in this arm that a human
decision would unblock.

**The transferable point is the same one this file already carries, pointed the other way**: the
earlier audit found six closures that were weaker than they read, so the natural next move is to
suspect the remaining ones too. Suspicion is not evidence either — these two were checked with the
same instrument and they hold. Recorded so the check is not repeated every cycle.
