# Rydberg split specs — base rate, measured 2026-08-31

## Why this file exists

Over several cycles I worked four hard molecules in a row — `ZnO__s01`, `NCO__s01`,
`oxalyl_fluoride__s01`, `ScF__s01` — all showing the same failure: diffuse orbitals rotated into an
active space and expelled again during optimisation. I began reasoning as though that were the normal
behaviour of a Rydberg split spec and built explanations for it (a guess-ordering hypothesis, since
qualified). **It is not the normal behaviour.** This is the measured base rate, recorded so a future
cycle does not repeat the over-generalisation.

Same failure mode as [[near-zero-noon-does-not-predict-diis-failure]]: a plausible rule inferred from
the handful of molecules most recently in front of me, rather than from the full sample.

## The numbers

All split specs (`mol_id__sNN`) with `diffuse_active_orbitals` set, i.e. closed and scanned:

| | count |
| --- | --- |
| **converged** | **35** |
| needs_review | **1** (`ZnO__s01`) |
| ended with **≥ 5** diffuse orbitals | **29** |
| ended with **< 5** | 7 — and 6 of those still **converged and closed** |

So the construction succeeds **35 of 36 times**. Ending below rule G's ≥5 threshold is also not itself
failure: six specs closed with 3–4 diffuse orbitals, having met rule G's gate on the acceptors they did
retain.

## The correlation, stated without turning it into a rule

`diffuse / virtual` in the closed window:

- specs retaining ≥5 diffuse: fractions **0.45 – 1.00**, median ≈ 0.71
- specs retaining <5: fractions **0.00 – 0.57**
- the two specs retaining **zero** — `ZnO__s01` (0/5) and `cyanogen_1__s01` (0/4) — are the only two
  with **≤ 5 virtuals**; every spec with ≥7 virtuals retained at least 3.

**This is not adopted as a design rule, for a specific reason.** `ZnO__s01`'s window was small *because*
I had already deliberately shrunk it (attempt 5's tailored space) after the wide versions failed — so
its low virtual count is a consequence of the failure, not an independent cause. Reading causation into
that would be fitting the explanation to the case. The honest statement is a correlation with a known
confound, and a derived cut here would need the sensitivity check CLAUDE.md demands before any verdict
is quoted from it.

## What this changes about the open work

The four hard molecules are the **tail**, not the pattern. `ZnO__s01`'s `needs_review` is the single
closure failure in 36, which is consistent with it being a genuinely difficult molecule rather than
evidence of a systematic defect in how these spaces are built.

The mechanism established on 2026-08-31 still stands and is independent of this count: **a diffuse
orbital survives if and only if states in the state-average occupy it** — measured on `imidazole__s01`
(8 diffuse, all with NOON 0.015–0.329, all states Rydberg) against `ScF__s01` (1 diffuse at NOON 0.005,
no Rydberg state formed). That explains *which* specs are hard without implying most of them are.

---

## UPDATE 2026-08-31 — `ZnO__s01` reopened, so the "1 closure failure in 36" line is stale

`ZnO__s01` went back to `running` at **attempt 06** (job 20252733). Its attempt-05 closure was a fired
give-up condition, not budget exhaustion (5 of 8 used), and its lever table asserted *"no untried lever
remains."* An untried one was found: **every attempt 01–05 read candidate orbitals from a CASSCF set,
and all of them admitted compact virtuals into the window alongside the diffuse candidates.** Attempt
05's own closure records the consequence — the window held orbitals at 0.84–1.95 Eh while the diffuse
manifold sat outside at 0.037–0.040 Eh.

The HF reference holds **six** cleanly diffuse orbitals in **three complete degenerate pairs**
(MO20/21 .801, MO29/30 .772, MO31/32 .964), **none of which was ever inside the active space**. Attempt
06 is CAS(6,9) = 3 donors + those six, seeded from the HF `.gbw`, with no compact virtual admitted.

**This bears directly on the correlation recorded above** and sharpens the confound already noted
there. The section says the two specs retaining zero diffuse orbitals are the only two with ≤ 5
virtuals, and warns that ZnO's small window was *"a consequence of the failure, not an independent
cause."* That framing was too generous to the closure: the window was small **and** compositionally
wrong, and only the second fault was ever varied. Attempt 06 tests the count and the composition
together, which is the honest test the correlation implies.

A **refutation condition is committed in the verdict**: if fewer than five of the six survive above 0.5
diffuse, attempt 05's finding is confirmed, the spec re-closes, and the lever is recorded as spent.
Either way this file's count needs rewriting once attempt 06 is read — do not quote "35 of 36" until
then.

---

## UPDATE 2026-08-31 (second) — final counts after three refutations

`ZnO__s01` (reopened, attempt 06) and `nitroxyl__s01` (attempt 04) both fired their committed
refutation conditions and are now `needs_review`. The consolidated mechanism record is
`logs/rydberg_orbital_count_cap.md`; the counts here are superseded as follows.

Closed Rydberg split specs, current:

| | count |
| --- | --- |
| **converged and closed** | **35** |
| **needs_review** | **3** — `ZnO__s01`, `nitroxyl__s01`, and `ScH` (budget-exhausted, unrelated) |

So the construction still succeeds on the large majority; the resistant specs are a small tail with a
now-identified common cause (**the diffuse-orbital count is capped by what the state-average can
occupy**, not by what the window offers). The earlier "1 closure failure in 36" line and the
`diffuse/virtual` correlation above should both be read against that file, which supersedes the
speculative causal reading offered here.

`ScF__s01` remains **open** at attempt 03, testing the one ladder-reachable lever left (`nroots`
6,10 → 12,18). Do not quote a final count for this class until it reads out.

---

## RE-MEASURED 2026-09-01 — the headline above is stale; the lesson is not

The figures at the top were measured on 2026-08-31 and read **"35 converged, 1 needs_review"**. They
are kept because they were honest when taken, but **do not quote them** — five more specs have since
closed as `needs_review` in this same class.

**Current, over all 68 `mol_id__sNN` split specs:**

| | count |
| --- | --- |
| **converged** | **59** |
| **needs_review** | **6** |
| running | 3 |

The six are **`ZnO__s01`, `ScF__s01`, `nitroxyl__s01`, `cyanogen_1__s02`, `NCO__s01`, `diazete__s01`** —
exactly the Rydberg-retention class in `rydberg_orbital_count_cap.md`.

**So the construction still succeeds on the large majority — 59 of 65 closed, ~91%** — and the file's
original point stands unchanged and is if anything better supported: **the hard cases are a tail, not
the pattern.** What has changed is only the size of the tail: one, then six. A rate quoted from a
single early sample drifts, and this file exists precisely because I once generalised from four
consecutive hard molecules.

**One caveat on the original selection criterion.** It counted specs "with `diffuse_active_orbitals`
set". That key is **not a `MoleculeState` field** — `save_state` drops it — so it survives only on specs
not re-saved since it was written by hand, currently **47 of 68**. The 2026-08-31 denominator of 36 was
therefore a subset of the split specs, not all of them, and is not comparable to the 65 closed here.
Counting *all* `__sNN` specs by status, as above, is the criterion that does not decay.

**The correlation section below is unrevisited** and should be treated as of its original date.
