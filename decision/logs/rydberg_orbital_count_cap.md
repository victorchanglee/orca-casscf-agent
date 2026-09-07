# ~~The diffuse-orbital count is capped by the STATE-AVERAGE, not by the window~~ — **TITLE WITHDRAWN 2026-09-04**

> **Read this box before the file.** The title above was written on 2026-08-31 and is **wrong**. Every
> molecule it was built on has since been reopened and closed **converged**. In **three of five** the
> cause was **coverage** — a window that stopped below the acceptor manifold; in the other two the
> coverage check correctly said *no* and the fix was elsewhere. In none of the five was the cause a cap
> on what the state-average could retain. The file is kept in full, superseded parts included, because the *route*
> from that conclusion to this one is the useful content. **The finding that survives is the one at the
> bottom: check coverage first, and it costs two numbers already on disk.** Scoreboard:
> `ZnO__s01` **converged 8/8**, `ZnS__s01` **converged 7/8**, `NCO__s01` **converged 8/8**,
> `nitroxyl__s01` **converged 6/8**, `ScF__s01` **converged 8/8**. None remains `needs_review`.

## Original title, 2026-08-31: three refutations

## Why this file exists

Four molecules in this sweep (`ZnO__s01`, `NCO__s01`, `oxalyl_fluoride__s01`, `ScF__s01`, and later
`nitroxyl__s01`) resisted rule G's construction in the same way: diffuse orbitals placed in an active
space came back out during optimisation. Over several cycles I tested three distinct explanations,
each with a refutation condition committed **before** the job ran. All three were refuted, and the
refutations agree with each other. This is the consolidated record, so the next cycle does not re-run
a spent lever.

## The three refutations

| lever | molecule | committed condition | result |
| --- | --- | --- | --- |
| **guess ordering** (occupation- vs energy-ordered) | `ScF__s01` a02 | ≥5 diffuse on the converged re-scan | **0 of 5** — collapse proceeded identically from an energy-ordered HF guess |
| **window composition** (admit no valence virtual at all) | `ZnO__s01` a06 | ≥5 of 6 diffuse retained | **1 of 6** — and the survivor sat at NOON 0.001 with no state on it |
| **rotation** (swap dead slots for diffuse ones) | `nitroxyl__s01` a04 | ≥5 diffuse | **4 again — the identical stationary point as a03** |

Every one of these ran on a **converged, below-HF, well-correlated** calculation. They are negative
results from sound runs, not failed jobs.

## What the three have in common

**A diffuse orbital survives if and only if states in the state-average occupy it.** Seen from three
sides:

- **Supply side** (`nitroxyl__s01` a04): offer *eight* diffuse orbitals and the converged window keeps
  the same *four*, at the same weights, with the same states on them. The scan matched attempt 03 to
  three decimals across all twelve active orbitals and the state table matched root for root — two
  runs differing only by a four-pair rotation converged to the same wavefunction. **A rotation changes
  the guess, not the space.** `oxalyl_fluoride__s01` produced this same identical-stationary-point
  result independently earlier in the sweep.
- **Demand side** (`ZnO__s01` a06): give the optimiser a window with *no* valence virtual and it pulls
  compact valence orbitals **in from outside** (MO19/MO20 → NOON 0.502/0.420), because ZnO's low-lying
  states genuinely are valence. Every state was a valence excitation into those pulled-in orbitals.
- **Ordering** (`ScF__s01` a02): the starting order is irrelevant, because the optimiser rearranges to
  serve the same average either way.

ZnO and nitroxyl are the same mechanism running in opposite directions — compact orbitals pulled *in*
where valence states dominate, diffuse orbitals pushed *out* where no state occupies them.

## What remains untried

1. **A state-specific rather than state-averaged treatment**, so the target Rydberg root's own density
   defines what the orbitals optimise against. This removes the circularity directly: an orbital must
   be occupied to be retained, and cannot be occupied unless retained. **Not reachable from
   CLAUDE.md's ladder** — recorded as a note for a reader with more tools, not as an attempt.
   `ZnO__s01`, `ScF__s01` and `nitroxyl__s01` reached this conclusion independently.
2. **Widening `nroots` far past the current window**, forcing the average onto configurations that
   occupy the remaining diffuse orbitals. This **is** ladder-reachable (rule E's coverage case) and is
   under test on `ScF__s01` attempt 03 (`nroots` 6,10 → 12,18) at the time of writing.

**Point 2 is the live question and it has not been pre-applied elsewhere.** Doing so would be a
fourth application of a same-shaped fix before its first test reads out — TASK.md condition 5's
pipeline failure. If ScF's widening works, `nitroxyl__s01` (3 of 8 attempts unused) and `ZnO__s01`
(2 of 8) are both worth reopening **on that evidence**.

## Honest statement of the stopping point

For each closed spec the claim recorded is **"no further lever"**, never "impossible". CLAUDE.md is
explicit that a structural-impossibility argument survives only until someone names an untried lever,
and that principle already reopened `ZnO__s01` once — correctly, on a lever its own closure had
missed. The distinction is not pedantic: it is what keeps the door open on evidence rather than on
optimism.

---

## CLOSED 2026-08-31 — the fourth lever is refuted, and the class is settled

`ScF__s01` attempt 03 tested the one ladder-reachable lever left open above: **widen the state-average
so it extends over the Rydberg manifold**, forcing the roots half of rule G's orbitals-and-roots
pairing.

**It was applied in full and did not hold.** Condition 3's coverage check passed decisively — 30
states topping at **4.790 eV**, past every Rydberg state the probe identified (2.08 / 2.08 / 2.59 /
3.90 / 4.39 eV) — so the mechanism was tested, not under-applied. Thirteen active orbitals still came
back with **one** diffuse among them (MO20, .643), against a committed bar of five.

| lever | spec | result |
| --- | --- | --- |
| guess ordering | `ScF__s01` a02 | **0 of 5** retained |
| window composition (all-diffuse virtuals) | `ZnO__s01` a06 | **1 of 6**, and that one unoccupied |
| rotation (swap dead slots for diffuse) | `nitroxyl__s01` a04 | **4 again — the identical stationary point** |
| **state-average coverage** | **`ScF__s01` a03** | **1 of 5, coverage demonstrably achieved** |

Every one on a converged, below-HF, well-correlated run, each under a refutation condition written
**before** the job ran.

**This resolves the branch conditions left open above.** `nitroxyl__s01`'s verdict committed to
reopening *"if ScF's widening works"*, and `ZnO__s01` was held on the same evidence. It did not work,
so **both stay closed on evidence** rather than on a decision not to revisit them. Point 2 of "What
remains untried" is now spent; only point 1 — a **state-specific** rather than state-averaged
treatment — remains, and it is not reachable from CLAUDE.md's ladder.

**A positive finding worth separating from the negative.** ScF a03 is the best-correlated attempt that
spec produced: CI weight **0.70686** (against 0.852), **16** rank-2 states (against five), and all
**12** Π pairs degenerate to ≤ 9.8e-04. Widening the average improved the *valence* description
substantially. It simply does not retain diffuse orbitals — which is the cap this file names, now
demonstrated from the demand side as well as the supply side.

Final tally for this class: **35 Rydberg split specs converged and closed; 4 `needs_review`**
(`ZnO__s01`, `nitroxyl__s01`, `cyanogen_1__s02`, `ScF__s01`), each with a fired refutation condition,
a specific reason, and unused attempt budget deliberately left unspent.

---

## FIFTH MOLECULE, and the one configuration that had never been tried — `NCO__s01` a04, 2026-08-31

Every earlier refutation left one gap, and `NCO__s01` closes it. Attempt 02 **rotated** diffuse
orbitals in but did **not converge**; attempt 03 **converged** under TRAH but had **not** been
rotated. So it was still arguable that rotation had never been given a converger able to hold it.
Attempt 04 is **both**: six rotations engaged (`Orbital energies were swapped` x6) with `orbstep TRAH`
retained, and it **converged** — `CASSCF CONVERGED AFTER 1061 CYCLES`, `ORCA TERMINATED NORMALLY`,
NEVPT2 completed.

**Five of the six rotated-in orbitals collapsed anyway.** Exponent scan on attempt 04's own molden,
active MO6-19:

| MO | 6 | 7 | 8 | 9 | 10 | **11** | 12 | 13 | 14 | 15 | 16 | 17 | 18 | 19 |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| NOON | 1.887 | 1.860 | 1.860 | 1.309 | 1.309 | **0.251** | 0.235 | 0.235 | 0.018 | 0.009 | 0.009 | 0.006 | 0.006 | 0.006 |
| diffuse | .009 | .001 | .001 | .005 | .005 | **.808** | .015 | .015 | .053 | .018 | .018 | .049 | .049 | .036 |

Committed bar was **five above 0.5**; the result is **one**.

**This is the cleanest statement of the mechanism the whole class has produced**, because it is visible
within a single converged run rather than across two: **the one diffuse orbital that survived is the
only one carrying occupation.** MO11 sits at NOON 0.251; every collapsed orbital sits at NOON <= 0.018.
Supply was ample (six offered); demand decided the outcome.

The run is sound on every other axis, which is what makes the negative result usable: ROOT 0
**-167.3482069008** against ROHF **-167.1784621** (0.169745 Eh below), CI weight **0.89039**, realised
space CAS(9,14), and the X 2Pi degeneracy intact to **1.7e-07 Eh**.

| lever | spec | result |
| --- | --- | --- |
| guess ordering | `ScF__s01` a02 | 0 of 5 retained |
| window composition (all-diffuse virtuals) | `ZnO__s01` a06 | 1 of 6, that one unoccupied |
| rotation, non-converging run | `nitroxyl__s01` a04 | 4 again — identical stationary point |
| state-average coverage (widen `nroots`) | `ScF__s01` a03 | 1 of 5, coverage achieved |
| **rotation WITH a converger that converges** | **`NCO__s01` a04** | **1 of 6, and it is the only occupied one** |

`NCO__s01` closes at **needs_review**, reason *"Rydberg acceptors will not survive optimisation"*,
**4 of 8 attempts used and 4 deliberately unspent**. Three states passing rule G's two-part gate on
MO11 are banked as **mixed** valence/Rydberg — 0.808 is the bottom edge of the Rydberg band and MO11
carries 0.251 ground occupation, so calling them clean Rydberg states would overstate them.

Class tally: **five molecules, five distinct levers, all refuted.** The only route left remains a
**state-specific** rather than state-averaged treatment, which CLAUDE.md's ladder does not offer.

---

## THE CLASS HAS A COUNTER-EXAMPLE — `pyridine__s01`, 2026-09-01, and it names an UNTRIED lever

Everything above records diffuse acceptors being expelled. **`pyridine__s01` kept them**, and the
difference is not the molecule — it is **how the space was built**.

| | parent `pyridine` | `pyridine__s01` |
| --- | --- | --- |
| realised window | `Active 17 - 23` (7 orbitals), CAS(8,7) | `Active 17 - 28` (12 orbitals), CAS(8,12) |
| guess | — | `MOREAD` from the **parent's own converged `.gbw`** |

Same starting MO. **Five orbitals ADDED on top; nothing substituted.** The retained valence virtuals
stayed valence (MO21 diffuse **0.015**, MO23 **0.034**) and the *added* orbitals carried the Rydberg
states (MO24 **0.983** at NOON 0.110, MO25 **0.824** at NOON 0.073). Rule G's two-part gate passed for
three states — T(ROOT 7) 7.526 eV and S(ROOT 6) 7.576 on MO24, S(ROOT 8) 7.847 on MO25.

**This is consistent with the class mechanism, not an exception to it.** The finding above is that a
diffuse orbital survives iff states in the state-average occupy it. Adding to a converged valence space
leaves the valence states holding their own orbitals, so the added ones are *free* to be occupied by
Rydberg states. Substituting takes the valence states' orbitals away, and the optimiser rebuilds them
out of whatever the window contains — which is exactly what `ZnO__s01` a06 and `NCO__s01` a04 measured.

### What the five closed specs actually did — checked, not assumed

| spec | parent (converged) | spec space | construction | add-construction tried? | budget left |
| --- | --- | --- | --- | --- | --- |
| `ZnO__s01` | CAS(6,7) | CAS(6,9) | a06 exponent selection, *"no compact virtual admitted"* | **NO — substitution** | 2 of 8 |
| `nitroxyl__s01` | CAS(12,10) | CAS(6,12) | a04 *"swap 4 dead compact orbitals for 4 diffuse"* | **NO — swap** | 4 of 8 |
| `NCO__s01` | CAS(15,12) | CAS(9,14) | a02/a04 *"rotate 5/6 diffuse INTO MO15-19"* | **NO — rotation in place** | 4 of 8 |
| `ScF__s01` | CAS(8,9) | CAS(8,13) | built at +4 orbitals | partly — **+4, one short of rule G's >= 5** | 5 of 8 |
| `cyanogen_1__s02` | CAS(12,10) | CAS(8,16) | a02 extended `norb` 14 -> 16 | partly — **+2, and from a different base** | 2 of 8 |

**So for at least three of the five, the construction that worked on pyridine was never attempted.**
CLAUDE.md is explicit that a give-up "survives only until someone named an untried lever", and that a
fix you have not thought of is indistinguishable from one that does not exist. **Those specs' "no
further lever" claims are hereby weakened to "no further lever *among those tried*"** — which is what
they should have said, and what this file now records.

### Why nothing is reopened yet

`diazete__s01` attempt 04 is **already the explicit test** of this construction — CAS(8,9) -> CAS(8,14),
adding the measured acceptors MO19-23 to a valence-containing space, with its refutation condition
committed before it ran. It is in flight.

Reopening five specs on one molecule's success would be TASK.md condition 5's pipeline failure: the
same fix applied across a batch without independent evidence for each. `pyridine__s01` was not a *test*
of the construction — it was simply built that way from the start, and its success is a strong hint
rather than a controlled result. **Wait for diazete.** If it also retains acceptors, that is two
independent confirmations and the closed specs get reopened **one at a time, each on its own evidence**,
starting with whichever has the clearest valence base to add to.

If diazete fails, the honest reading is that pyridine's retention owes something to pyridine — a
well-separated valence manifold and a probe that was positive on five acceptors at 0.560-0.989 — and the
class conclusion stands.

---

## THE ADD-CONSTRUCTION IS MOLECULE-DEPENDENT — `diazete__s01` a04 refutes it, 2026-09-01

The counter-example section above named `pyridine__s01` as evidence that **adding** acceptors to a
converged valence space works where **substituting** them in does not, and set `diazete__s01` a04 as
the explicit test. **It has read out, and the answer is negative.**

Attempt 04 was the construction exactly: parent's converged window extended CAS(8,9) -> **CAS(8,14)**
(`Active 10 - 23`), the five acceptors MO19-23 **added** on top of a valence-containing space, seeded
by `MOREAD`, with the refutation condition committed before the job ran. It **converged** — energy
criterion at macro 84, `ORCA TERMINATED NORMALLY`, NEVPT2 complete — on a sound wavefunction: singlet
ROOT 0 **-185.8581931154**, 0.136986 Eh below RHF, CI weight **0.80467**, and **66.9 mEh below** attempt
03's ground at a larger space.

**Zero of 18 roots occupy MO19-23**, and the acceptors were **expelled**, not merely unoccupied:

| MO | 19 | 20 | 21 | 22 | 23 |
| --- | --- | --- | --- | --- | --- |
| diffuse at submission | 0.977 | 0.884 | 0.902 | 0.971 | 0.980 |
| **diffuse at convergence** | **0.087** | **0.164** | **0.352** | **0.159** | **0.064** |
| NOON | 0.008 | 0.007 | 0.005 | 0.005 | 0.003 |

The sorted-NOON L1 step list dates it: steps at macros **4, 5** (reseed settling) then a burst at
**62, 63, 64**, after which the run settled into a new minimum. **The acceptors were held for 61 macros
and lost in three** — a late rearrangement, not drift that never held them. That distinction was only
readable because the steps were dated while the job ran.

### What this does to the reopening question

**`pyridine__s01` kept its acceptors under this construction; `diazete__s01` lost them under it.** So
the construction is **molecule-dependent, not a general remedy**, and the two-confirmation test set out
above is **not passed**. `ZnO__s01`, `nitroxyl__s01` and `NCO__s01` **stay closed**. Their claims remain
*"no further lever among those tried"* — still literally true, but no longer pointing at an obviously
promising untried one.

### What plausibly separates the two, stated as a hypothesis rather than a finding

pyridine's probe was positive on **five** acceptors at 0.560-0.989 against a well-separated valence
manifold, and its added orbitals came back **occupied** (NOON 0.110 and 0.073). Diazete's came back at
NOON <= 0.008. That is the class mechanism unchanged: **a diffuse orbital survives iff states in the
state-average occupy it.** Adding rather than substituting removes one obstacle — it stops the valence
states from cannibalising the added orbitals — but it does not create the demand that keeps them.

**Class tally: six molecules.** `ZnO__s01`, `ScF__s01`, `nitroxyl__s01`, `cyanogen_1__s02`, `NCO__s01`
and now `diazete__s01`, against one success (`pyridine__s01`). Six distinct levers refuted: guess
ordering, all-diffuse window composition, rotation, rotation-with-a-converger-that-converges,
state-average widening, and now **adding acceptors to a valence-containing space**.

---

## 2026-09-01 — `ZnO__s01` IS WITHDRAWN FROM THIS RECORD. Its failure was coverage, not retention.

Every row above naming `ZnO__s01` reads its attempt 06 as evidence that diffuse orbitals will not
survive optimisation: *"1 of 6, and the survivor sat at NOON 0.001 with no state on it."* That reading
was wrong, and the correction is the sharpest single result this class has produced.

**Attempt 07 changed one thing — `nroots 6,6 → 14,14`** — reproducing attempt 06's construction
otherwise byte-for-byte (verified by `diff`: the rendered inputs differ in one line). Result:

| | attempt 06 | **attempt 07** |
| --- | --- | --- |
| active orbitals above 0.5 diffuse | **1** | **4** (MO21/22 at 0.980, MO23/24 at 0.523 — two clean degenerate pairs) |
| their NOONs | 0.001 | **0.142, 0.142, 0.134, 0.134** |
| roots occupying a diffuse orbital | **0 of 12** | **15 of 28** |
| window top | 5.42 eV | 8.58 eV |

The diffuse-occupying states sit at **7.69–8.58 eV**. Attempt 06's window topped out at **5.42 eV**. So
nothing in that average was ever asking for those orbitals, and rule G says exactly what happens then:
*"a diffuse orbital added while `nroots` still covers only valence states stays empty and gets rotated
back out."*

**Six attempts on this spec varied the orbitals — rotation, drift cure, tailored space,
exponent-selected all-diffuse window — and not one widened the state-average.** Rule G's pairing has
two halves and only one of them was ever supplied here. The "demand side" paragraph above, which reads
attempt 06's compact-orbital pull-in as *"ZnO's low-lying states are genuinely valence"*, is correct as
far as it goes and was over-generalised: ZnO's low-lying states are valence, and its **high**-lying
ones at 7.7–8.6 eV are not, and the window never reached them.

**What this does and does not change.**

- **Withdrawn**: `ZnO__s01` a06 as evidence for the window-composition lever failing, and `ZnO__s01` as
  a member of the "acceptors will not survive optimisation" class. On this molecule they survive as
  soon as states that use them are in the average.
- **Not withdrawn**: `ScF__s01` a03, which widened to 30 states reaching **past** its probe's identified
  Rydberg energies and still retained 1 of 5. ScF's window *did* reach the region; ZnO's did not. Those
  are different measurements and the ScF result stands on its own.
- **Not exported**: this is a finding about ZnO. `nitroxyl__s01` and `diazete__s01` have not been
  checked for the same gap and are not reclassified by analogy — that is the error this whole audit
  exists to undo. Each gets its own re-examination; `nitroxyl__s01` is next in
  `logs/early_closure_audit.md`.

**The general lesson, which is procedural and does transfer.** Before recording a retention failure,
check that the state-average actually reaches the energies at which the acceptor states live. It is a
two-line comparison — the window's top excitation energy against the probe's lowest A/I→V state — and
here it would have saved five attempts.

---

## 2026-09-02 — THE RETENTION COUNT WAS NEVER A GATE. Whole framing corrected.

Everything above measures how many diffuse orbitals *survive optimisation*, treats a low number as a
failure to be cured, and calls the resulting count a **cap**. That framing is sound as a
**measurement** and wrong as a **criterion**, and the distinction was invisible while the two were
never separated.

**Rule G names the number once, and it is a count of orbitals ADDED**, with the reason attached:
*"the acceptor isn't known individually in advance — a state's acceptor may be any of several nearby
virtuals, and adding a subset leaves it unable to form; the whole neighbourhood is what's reliable."*
That is a prescription for the **action**. The neighbourhood is deliberately oversized precisely
because most of it is expected *not* to be the acceptor — so a retained count below five is the
**designed** outcome, not a defect.

Rule G's acceptance test is stated separately, in its own paragraph, and is **per state**: the
dominant configuration occupies an *added* orbital, **and** that orbital is verified diffuse in this
run. No retained-orbital count appears in it anywhere. Its named diagnosis for a failed gate is *"too
few orbitals added"* — about the action again, never about how many came back.

**This arm was running both criteria at once.** `ZnO__s01` a07/a08 banked **16 rows on four** retained
diffuse orbitals under the per-state gate; `nitroxyl__s01` refused **nine states on four**. Same
count, opposite disposition, decided by which sentence went into which conditions block.

**Withdrawn**: the `≥ 5 retained` bar, arm-wide. **Retained (as measurements, not verdicts)**: every
count in this file, including `ScF__s01` a03's 1-of-5 after a 30-state widening — that result is a
real and still-unexplained observation about ScF, and nothing here reinterprets it as a pass.

**Why the two levers in this file kept failing is now legible.** They were aimed at the retained
count, and three separate attempts refuted the idea that any of them moves it: window composition
(`nitroxyl__s01` a04 — eight diffuse offered, identical stationary point, four kept), coverage
(`ScF__s01` a03), demand (`nitroxyl__s01` a05 — occupations +47%/+49%, count unmoved). **A quantity
that no available lever moves is not an acceptance criterion; used as one it is an exclusion
criterion**, and CLAUDE.md's opening section is explicit that a molecule which does not fit the
current approach is *"evidence about that molecule, not a failure to be refused, patched around, or
excluded."*

So this file's two general lessons now stand as a pair, and the second is the more expensive one:

1. Before recording a retention failure, check the state-average actually reaches the energies where
   the acceptor states live. (`ZnO__s01`, five attempts.)
2. Before recording *any* failure against a threshold, check the policy names **that quantity**. Rule
   G's five and this arm's five were different numbers wearing the same digit for three attempts on
   `nitroxyl__s01` and one whole spec's closure.

### Scope of the withdrawn bar — corrected same day

The entry above was written believing the bar was a near-one-off. A proper screen says otherwise and
the correction is recorded here rather than left in one spec's verdict:

- **Stated as a PRIMARY condition in tens of specs**, not one: **31** by a narrow pattern, **49**
  candidates by a deliberately over-inclusive net. The narrow pattern missed `isobutene__s01`
  (*"≥ 5 orbitals above 0.5"* — no adjacent "diffuse") and `imidazole__s01`. No decision turns on the
  exact figure, so none is manufactured; the order of magnitude is the point.
- **Recorded an explicit FAIL in three specs**: `ScF__s01` (a02 **zero**, a03 **one**), `NCO__s01`
  (a04, **1 of 14**), `nitroxyl__s01` (**four**, three times). `ScF__s01` and `NCO__s01` had already
  been reopened on other grounds; `nitroxyl__s01` was the only one **still standing on it**.
- **No banked row anywhere was refused by it.** Checked rather than assumed:
  `oxalyl_fluoride__s01`'s nine withheld valence states and its withheld double are **per-state
  character** calls (acceptors at 0.026 / 0.016 diffuse) — rule G's gate working correctly, unaffected;
  `NCO__s01` banked its MO11 states (0.808 diffuse, NOON 0.251).
- **`NCO__s01` had already got there on its own.** Its attempt-06 conditions, written before this
  correction, read *"rule G's two-part gate … and the count at ≥ 0.5 diffuse is **recorded either
  way**"*. The convention was drifting right where the evidence was densest; what was missing was a
  single statement of it in one place, which is what this file now is.

**The method error is worth more than the correction.** The understated scope came from grepping for
phrasings already in mind — the same narrowing that produced the bar, one level up. Lesson 2 above
therefore has a companion: **screen deliberately wider than the target and classify by reading.** An
"only X" claim is precisely what a narrow screen manufactures and cannot support.

### 2026-09-02 — the coverage check is now 3 for 3, and NCO__s01 makes it a pattern rather than two anecdotes

Lesson 1 of this file ("before recording a retention failure, check the state-average actually reaches
the energies where the acceptor states live") was written off `ZnO__s01` and explicitly **not**
exported: *"this is a finding about ZnO. `nitroxyl__s01` and `diazete__s01` have not been checked for
the same gap and are not reclassified by analogy — each gets its own re-examination."* That restraint
was right, and the re-examinations have now been done one molecule at a time:

| spec | window top | first diffuse-acceptor state | verdict |
| --- | --- | --- | --- |
| `ZnO__s01` | 5.42 eV | ≥ 5.64 eV (probe A/I→V) | **coverage.** Reopened, closed converged 8/8 with 16 states |
| `ZnS__s01` | **1.63 eV** (a05) | 4.938 eV (probe) | **coverage.** a07 widened to 8.3–8.6 eV → 14 gate-passing roots, closed converged 7/8 |
| `NCO__s01` | **8.456 eV** (a04) | **8.972 eV** (probe state 8) | **coverage.** Six attempts of orbital/rotation/weighting work; a07 widens `nroots 12 → 24` |
| `nitroxyl__s01` | — | — | check run, came out **NEGATIVE** — no coverage gap; its four retained orbitals were genuinely occupied by nine roots |

**Three of four molecules that looked like retention failures were coverage failures**, and the fourth
was correctly diagnosed. The check has never been wrong and it costs one comparison of two numbers
already on disk.

**NCO adds the mechanism for why the DEMAND lever cannot rescue a coverage failure**, which `ZnO__s01`
observed and this spec now explains: `weights[i]` redistributes demand among the roots that *exist* in
the window. If not one of them is a diffuse-acceptor state, up-weighting any of them cannot pull
diffuse density in — there is nothing to concentrate. So a weighting attempt on an under-covered window
is not merely unlikely to work, it is **structurally incapable** of working, and the two attempts it
costs are predictable in advance from the one comparison above.

**Order the two checks accordingly.** Coverage first, always — it is free, it is decided by two numbers
already written down, and it determines whether *any* demand- or orbital-side lever can do anything at
all.


---

## 2026-09-04 — the last two entries on the scoreboard, and what the file finally establishes

`NCO__s01` and `ScF__s01` were the two rows still open when the table above was written. Both closed
this day, and they closed **differently**, which is the point.

**`NCO__s01` — coverage, confirmed exactly as the table predicted.** `nroots 12 → 24` took the window
from 8.456 eV to **11.918 eV**, and **8 of 24 roots** now occupy MO11 — the orbital that had sat in the
space at 0.808 diffuse through six attempts with **zero** roots on it. The prediction in the row above
was made before the run and is confirmed to the letter. One detail sharpens it further: the lowest
gate-passing root is at **7.669 eV**, *below* attempt 04's 8.456 ceiling — so a04 had room for that
state and still did not form it. **A wider average changes which states form; it does not merely extend
the list.**

**`ScF__s01` — NOT coverage.** Its window already covered its probe's Rydberg states at 3.90/4.39 eV,
so the free check came out negative, as it did for `nitroxyl__s01`. What it needed was a **combination**:
`weights[i]` alone reached 0.789 diffuseness and limit-cycled; the drift cure alone converged and reached
0.345; the two together converged **and** reached 0.567/0.566 on two orbitals, on the eighth and last
attempt.

**So the corrected general statement is narrower and more useful than either the original title or a
simple inversion of it.** Of five molecules that looked like retention failures: **three were coverage**
(`ZnO__s01`, `ZnS__s01`, `NCO__s01`), **one was correctly diagnosed as not-coverage and needed no
widening** (`nitroxyl__s01`), and **one was not coverage and needed two levers at once**
(`ScF__s01`). The coverage check never gave a wrong answer in five uses — including the two times it
said *no*, which is what makes it worth running rather than assuming.

**What is emphatically NOT established** is the original title. No molecule here demonstrated a cap on
retained diffuse orbitals imposed by the state-average. The `≥ 5 retained` bar that grew out of that
idea was withdrawn arm-wide on 2026-09-02 as *"an exclusion criterion, not an acceptance criterion"*,
and nothing since has argued for reinstating it.
