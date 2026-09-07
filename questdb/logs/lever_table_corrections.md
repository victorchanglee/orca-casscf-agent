# Lever-table corrections — claims that struck a lever off a give-up table and were wrong

TASK.md step 3 lets a spec close before attempt 8 only on a **fired** give-up
condition. "Every lever is spent" is one such condition, so the lever table in a
closing verdict is load-bearing: if it strikes off a lever that is actually
available, the closure is not earned and the spec must be reopened.

This file records corrections to those tables. One entry per false claim, with
the specs it reached and the evidence that refutes it.

---

## 1. "state-average weights (excluded on manual 3.13)" — FALSE CITATION

**Found:** 2026-09-02, during the TASK.md audit tick, while using `bweight` as a
live lever on `furan__s04`.

**The claim.** 26 closing verdicts strike state-average weights off their lever
tables with the phrase *"state-average weights (excluded on manual 3.13, and
measured twice this session)"*.

**What manual 3.13 actually says.** It does not exclude weights anywhere. It
documents them as the supported custom weighting scheme —

    manual/orca/text/3.13 CASSCF and RAS-ORMAS (ORCA 6.1).txt, lines 280-298:
      "the program by default chooses equal weights for the multiplicity
       blocks. Roots within a given block have equal weight. Users can define
       a custom weighting scheme for the multiplicity blocks and roots:
         bweight 2,1
         weights[0] = 0.5,0.2,0.2,0.2
         weights[1] = 0.7,0.3"

— and, at lines 3128-3143, presents weight adjustment as the documented way to
get orbitals better suited to states of different character:

      "The state-average procedure might not do justice to the different nature
       of the states (n -> pi* versus pi -> pi*). The agreement should be
       better with the orbitals optimized for each state. In ORCA,
       state-specific optimization are realized adjusting the weights"

That is the exact use the 26 verdicts declared unavailable. The only thing
manual 3.13 discourages is `ShiftUp`/`ShiftDn` under the default SuperCI_PT —
a different keyword family, and the likely source of the confusion.

**Measured refutation, not just a re-reading.** `furan__s04` attempt 3,
2026-09-02: `bweight 1,3` on an otherwise unchanged setup moved the realised
per-irrep distribution

    attempt 2  (equal weights)   {A2:2, B1:2, B2:1}
    attempt 3  (0.75 on the B2 block)  {A1:1, A2:2, B1:2}

ORCA's own echo (`BLOCK 0 WEIGHT= 0.7500`) confirms the keyword engaged. So the
weighting is a lever on the realised active space, as CLAUDE.md states and as
these verdicts denied.

**Reach.** 26 specs, ALL closed `not_reproduced` at attempt 3-7, none at 8:

    acetone__s04     acrolein__s00   acrolein__s03   alch2__s06
    allyl__s03       allyl__s04      allyl__s06      bef__s00
    bef__s01         beh__s02        beh__s03        beh__s06
    benzene__s01     benzene__s02    benzene__s05    benzene__s07
    benzene__s08     benzoquinone__s01  benzoquinone__s02  benzoquinone__s03
    benzoquinone__s05  beryllium__s00  bh2__s04       bh2__s06
    butadiene__s00   butadiene__s03

**None of the 26 ever ran a weights attempt.** Checked directly:
`grep -lE "^ *(bweight|weights\[)" runs/<spec>/attempt_*/<spec>.inp` returns
zero files for every one of them. The "measured twice" half of the phrase refers
to measurements on *other* specs (`acetone__s00` ran `bweight 1,2` and
`weights[1] = 0.05,0.95`), transferred in.

**What is fair to the original claim.** The lever is live but low-yield: across
the sweep it has been measured null roughly two dozen times over about a dozen
specs, against one positive (furan__s04 above). A verdict saying "weights were
measured on this spec and did nothing" would be sound evidence. What is not
sound is (a) the manual citation, which is false, and (b) transferring a null
from two specs onto 26 that never ran it — the same cross-spec inference this
arm has been burned by repeatedly.

**Consequence.** These 26 closures are not earned under TASK.md step 3. They
should be reopened and worked in `mol_id` order as the normal loop reaches them,
with the weights lever actually run rather than cited away. Their budgets are
intact (3-7 of 8 used), so reopening costs nothing already spent.

**Standing correction.** Do not write "excluded on manual 3.13" about weights
again. If weights are to be struck off a lever table, the entry must say
"measured on THIS spec, attempt NN, distribution unchanged" and point at the
input that ran it.

---

## 2. "furan__s04 attempt 3, `bweight 1,3` **on an otherwise unchanged setup**" — CONFOUNDED

**Found:** 2026-09-03, after eight independent weighting nulls made the single
positive worth re-examining.

**The claim.** Section 1 above cites `furan__s04` attempt 3 as the *measured*
refutation of "weights cannot move the realised active space", stating that
`bweight 1,3` **on an otherwise unchanged setup** moved the distribution
{A2:2, B1:2, B2:1} -> {A1:1, A2:2, B1:2}.

**The setup was not otherwise unchanged.** `diff` of the two rendered inputs:

    attempt_02  %moinp ".../furan__s04/attempt_01/furan__s04.gbw"
    attempt_03  %moinp ".../furan__s04/attempt_02/furan__s04.gbw"
    attempt_03  + bweight 1,3

**TWO** changes, not one — the seed AND the weighting. And the seed change is
not cosmetic: attempt 1 was **CORRUPT**, +1.8762 Eh ABOVE the -228.709802 Eh HF
gate, while attempt 2 was sound at -0.0449 Eh below it. So the distribution
shift cannot be attributed to the weighting; it is equally consistent with the
seed change alone.

**What this does and does not overturn.**

- It does NOT restore the original false citation. Manual 3.13 lines 280-298 and
  3128-3143 document `bweight`/`weights[i]`; they are a real, supported lever and
  CLAUDE.md requires trying them before "not realisable" is a finding. Section 1
  stands on that point.
- It DOES remove the only measured evidence that weights move the per-irrep
  distribution. Measured null since, with the keyword verified engaged against
  ORCA's own `BLOCK n WEIGHT=` / `ROOT=k WEIGHT=` echo every time, at three
  distinct forms:
      block-level  `bweight`      acetone__s01/s04, acrolein__s00/s03, allyl__s03/s04/s05/s06,
                                  bef__s00, beh__s02..s06, bh2__s04/s06, benzene, butadiene
      per-root     `weights[i]`   acrolein__s03, allyl__s04/s06, beryllium__s00, bh2__s04
      staged       weighted density reseeded, weighting removed
                                  allyl__s04, allyl__s06 (att 8), beryllium__s00, bh2__s06
  Not one moved a per-irrep count.

**A structural argument I floated and then refuted with this same case.** It is
tempting to explain the nulls by saying a same-size CASSCF `.gbw` reseed
reproduces the window verbatim, so the staged form is impossible by
construction. `furan__s04` attempt 3 refutes that: it seeded from attempt 2's
same-size converged `.gbw` and DID come back with a different distribution. The
window is re-cut from the fed-in orbitals by `GuessMode=FMatrix`, which builds an
effective one-electron operator from their ENERGIES and rediagonalises (manual
2.20.2) — so a reseed CAN reorder. The staged tests were therefore real
experiments, not foregone conclusions, and their nulls are evidence.

**Standing correction.** Do not cite `furan__s04` as evidence that weights move
the realised space. If that claim is to be made, it needs a run that changes the
weighting and NOTHING else — same seed, same everything — which none of the runs
on record does. Until then the honest summary is: weights are a documented lever
that must be tried and reported, they demonstrably change the averaged density,
the energies and the converged natural orbitals, and they have never been shown
to change the per-irrep counts of the window.

---

## 3. `irreps: None` left in `state.json` by a symmetry-dropped attempt — a SILENT hazard on resume

A deliberate symmetry-off attempt (the S51 route) writes its flattened controls
back into `state.json` and they persist. Measured on `benzene__s08` (2026-09-03),
whose state carried `irreps: None` / `nroots: 1,2` / a leftover `bweight 1,2`
while `attempt_01` had rendered `irrep 0,7` / `nroots 1,1` under `! UseSym`.

**Why it is silent rather than loud.** Rendering from that state drops `! UseSym`,
so ORCA prints no per-irrep counts, so `readback.py` reports readback 3 as
**UNVERIFIABLE — not MISMATCH** and the run comes back `overall: PASS` on a space
nobody can see. A spec whose state-average selects roots BY IRREP then silently
computes different states.

**Scan (2026-09-03): 18 specs** hold `irreps: None` with at least one symmetric
attempt on disk and no final outcome:

    benzene__s06  benzene__s07  cyclopropenethione__s01  furan__s02  furan__s04
    furan__s05    furan__s07    methylenecyclopropene__s00  methylenecyclopropene__s04
    sco__s00      triazine__s04 triazine__s05  triazine__s06  vinyl__s03
    vinyl__s04    vinyl__s05    vinyl__s06     znh__s09

**This list is a HAZARD list, not a defect list, and must not be mass-fixed.**
Some of those specs are *deliberately* symmetry-free right now — `vinyl__s06`
attempt 5 is the documented symmetry-off route taken after all three guesses were
measured to miss the published 10/4 split. A sweep that "repaired" them all would
corrupt the intentional ones, which is the one-procedure-over-many-molecules
mistake in miniature.

**The rule instead:** before submitting to any spec on this list, restore `irreps`,
`nroots` and `mults` by reading them off the last **symmetric** rendered input for
that spec — never from recollection, never from the reference table alone — and
clear `extra_casscf_lines` left by the nosym attempt. Then diff the rendered input
against that symmetric attempt and confirm `! UseSym` is present before the job
runs. Applied on `benzene__s08` attempt 5.

---

## 4. "S51: an Ag-free active space is corrupted under `! UseSym`" — a strong TENDENCY, not a rule

`qtools/submit_nosym.py` states the base rate as **23 of 23** converged Ag-free
runs corrupted against **0 of 222** for spaces containing a totally-symmetric
orbital, and several verdicts have leaned on it as though it were a law. It is
not. Counter-examples now on record:

- `diacetylene__s01` (already noted before this session)
- **`benzene__s02` attempts 1 and 4** (2026-09-03): realised window
  `{B2g:1, B3g:2, Au:1, B1u:2, B2u:1}` — no Ag — and both converge **sound**,
  49 and 56 mEh *below* the −230.781528 Eh gate at CI weight ~0.88.

**The distinction that does hold on benzene, and is sharper.** Read against the
*realised* window rather than the published one:

- `benzene__s05` realises its Ag-free published space **exactly** → corrupt at
  +17.09 Eh (and +16.75 after equal-per-state reweighting with engagement
  verified).
- `benzene__s01`, `s07`, `s08` publish the same Ag-free space, realise an
  Ag-*containing* window instead → **sound but wrong**.

So on this molecule you can have the right space or a sound energy, not both.
That is a statement about a bind, not about a mechanism.

**Weighting is eliminated as the mechanism**, by direct test rather than by
argument. `benzene__s05` attempt 7 ran `bweight 3,1` on its unbalanced 3+1
average, ORCA's echo confirmed all four states at 0.25, and the ground stayed
+16.75 Eh above the gate. The prediction that it would was written into
`benzoquinone__s03`'s verdict the tick *before* the result existed, on the
grounds that `benzoquinone__s03` shows the same ~17 Eh corruption on a
state-average with no skew at all (single block, two roots at 0.500).

**Live hypothesis, under test, not yet established.** `%Sym SymRelaxSCF True`
(manual 2.19 Table 2.67; Boolean, default **False** — *"whether orbital
occupation numbers of each irreducible representation are allowed to change
during SCF"*). It is the only manual keyword naming the quantity CLAUDE.md
identifies as the fault when a window realises exact per-irrep counts and still
sits hartrees above HF: the **inactive** occupations. Being tested on three
specs deliberately spanning both failure modes — `benzoquinone__s03` and
`benzene__s05` (corrupt), `benzene__s01` (wrong window). It may be inert: a
CASSCF job with `MOREAD` runs no separate SCF at all. **Do not cite it as a fix
until one of those three reports engagement plus a repaired gate.**

---

## 5. "A same-size reseed can re-cut the window" — FIVE clean negatives, and the one cited positive is confounded

CLAUDE.md and this arm's notes have carried the claim that feeding a converged
CASSCF density back into a same-size run can return a **different** per-irrep
distribution, because `GuessMode=FMatrix` builds an effective one-electron
operator from the fed-in orbitals' *energies* and rediagonalises (manual
2.20.2). That mechanism is real. The effect, on a **self**-reseed, is not.

Measured 2026-09-03 — each is a spec reseeded from its OWN converged `.gbw`,
one change against its baseline, window read back every time:

| spec | donor | reseeded ground | gap | window |
| --- | --- | --- | --- | --- |
| `imidazole__s05` | att 2, −224.9654857 | −224.9654849 | **0.8 µEh** | unchanged |
| `imidazole__s00` | att 3, −224.9616506 | −224.9616484 | **2.2 µEh** | unchanged |
| `benzene__s01` | att 1, −230.8459298 | −230.8459365 | **6.7 µEh** | unchanged |
| `beh__s05` | att 7, −15.1722285 | −15.1722125 | **16 µEh** | unchanged |
| `benzene__s08` | att 5, −230.8573066 | −230.8575116 | **0.2 mEh** | unchanged |

Five specs, three molecules, two point groups, and one of them (`benzene__s08`)
reseeded a *converger-pinned* density rather than a default one — so it is not
the density's provenance that matters. Natural occupations reproduce to four
decimals in every case.

**The cited positive is confounded and was already known to be.** Section 2 of
this file records that `furan__s04` attempt 3 — the case behind "reseeds can
reorder" — diffs as **two** changes (the seed moved *and* `bweight` was added)
and its attempt 1 was CORRUPT at +1.88 Eh above the gate. It is also a *sibling*
reseed, not a self-reseed.

**How to apply.** A self-reseed is still worth one attempt where the window is
wrong by an *adjacent* near-degenerate pair — that is the case the mechanism
could plausibly touch, and it is why `imidazole__s03` still has one running. But
it should no longer be described as a lever likely to move a distribution, and a
lever table entry for it must now read "measured null on this spec, attempt NN"
alongside this table rather than citing the mechanism as if it were an effect.

~~A **sibling**-donor reseed is a different experiment and is NOT covered by these
five: it feeds a density whose per-irrep assignment differs from the recipient's
own.~~ **CORRECTED 2026-09-03 — that exception does not survive its own test.**
`glyoxal__s01` attempt 3 seeded from `glyoxal__s00`'s converged density, whose
realised window `{Ag:4, Bg:2, Au:2, Bu:4}` has **three of four** of the
recipient's published counts right — including the `Ag:4` both guess orderings
miss. The run came back with `{Ag:5, Bg:2, Au:2, Bu:4}`: the recipient's own
**guess_nat** window, reproduced to 44 µEh, not the donor's. The donor's
per-irrep assignment did not transfer.

Both routes are null for one reason: `GuessMode=FMatrix` rediagonalises an
operator built from the fed-in orbitals' **energies**, and a converged CASSCF
density — the recipient's or a sibling's — carries orbital energies that order
essentially like the guess it came from. So a reseed re-derives the window
rather than inheriting it, whoever produced the density.

---

## 6. `%Sym SymRelaxSCF True` — hypothesis REFUTED. Engaged, and changed nothing.

Proposed 2026-09-03 as a mechanism for S51 (an active space realising the
published per-irrep counts exactly and still converging hartrees above HF).
Manual 2.19 Table 2.67: Boolean, default **False**, *"Indicates whether orbital
occupation numbers of each irreducible representation are allowed to change
during SCF."* It is the only manual keyword naming the quantity CLAUDE.md
identifies as the fault in that situation — the **inactive** occupations.

Tested on **three specs deliberately spanning both failure modes**, one change
each against a stated baseline:

| spec | mode | result | vs. the run without it |
| --- | --- | --- | --- |
| `benzoquinone__s03` | corrupt, space MATCH | +16.9719 Eh | **identical** to att 1/2/4 |
| `benzene__s05` | corrupt, space MATCH | +17.0936 Eh | **identical** to att 6 |
| `benzene__s01` | sound, wrong window | −230.8459298 Eh | **identical to attempt 1 in every decimal**, window unchanged |

**It is a NULL, not a VOID — ORCA confirms engagement in its own words.** The
`SYMMETRY HANDLING SETUP` block prints, on all three:

    Irrep occupations will be allowed to change during SCF cycles!

So the keyword was read and applied. It simply had no effect on the energy, the
window, or the natural occupations.

**Why, and it is visible three lines further down the same output.** The
confirmation sits in the GUESS section, and the guess is `MOREAD`:

    INITIAL GUESS: MOREAD
    Occupation numbers will be reassigned to an Aufbau configuration

A CASSCF job seeded with `MOREAD` runs **no SCF cycles at all** — CLAUDE.md
already records this ("ORCA goes `INITIAL GUESS: MOREAD` straight into CASSCF
with zero `SCF CONVERGED AFTER` lines"). A setting scoped to "during SCF cycles"
therefore governs nothing here. That possibility was written into all three
acceptance conditions in advance; it is now measured rather than speculated.

**How to apply.** Do not spend an attempt on `SymRelaxSCF` in this arm while the
guess is `MOREAD`, which is essentially every spec. It could only matter for a
run that performs its own SCF, and no spec here does. S51 remains unexplained;
weighting was eliminated earlier (`benzene__s05` att 7, `bweight 3,1`, engagement
verified, still +16.75 Eh), so the two candidate mechanisms proposed this session
are both closed.

---

## 7. "Attempt 1 used a guess" — it usually did NOT, and this has nearly closed four guess sets early

`submit_spec.py` renders attempt 1 with `last_gbw = None`, so the input carries
**no `! MOREAD` and no `%moinp` at all** — ORCA's own default guess. That is not
one of the three prepped orderings (`guess_sym`, `guess_nat`, `guess_rlx`), but
an attempt list reads as though an ordering had been tried.

**Caught four times in one session (2026-09-03)**, each within one attempt of
writing "the guess set is spent" into a lever table:

| spec | attempts that looked like a full set | ordering actually never fed in |
| --- | --- | --- |
| `glyoxal__s01` | default, — | `guess_nat` (ran att 2, window MOVED) |
| `imidazole__s00` | default, sym, nat + 3 more | **`guess_rlx`** |
| `imidazole__s04` | default, sym, reseed | **`guess_nat` and `guess_rlx`** |
| `imidazole__s05` | default, nat, pins, weights, reseed, sym | **`guess_rlx`** |

On `glyoxal__s01` the missed ordering was not a formality: feeding `guess_nat`
moved the realised window for the first time on that spec, exactly as
`window_pattern` predicted, and 61 mEh deeper.

**The check, before writing any "guess set complete" claim:**

    grep -L moinp runs/<spec>/attempt_*/<spec>.inp     # attempts with NO seed at all
    grep -h moinp runs/<spec>/attempt_*/<spec>.inp | sed 's/.*runs//' | sort -u

The second command lists the distinct orbital sources actually fed in. A spec
has the prepped set only when `guess_sym`, `guess_nat` **and** `guess_rlx` all
appear. ORCA's default guess is a fourth, separate source — worth counting, but
it is not `guess_nat` even when it happens to realise the same irrep pattern.

---

## 8. The dominant failure mode of this arm: a CROSS-IRREP exchange, which has no legal lever

Recorded because it now covers six specs across three molecules and two point
groups, and because it is the reason those specs close rather than a symptom of
insufficient effort.

Under `! UseSym` CLAUDE.md permits **within**-irrep rotation only — which cannot
change a per-irrep *count* — while a **cross**-irrep swap corrupts the symmetry
assignment silently (clean convergence, energy hartrees above HF). The only
remaining lever on the per-irrep distribution is the guess ordering. So once the
orbital-source set is spent, a discrepancy that is *one irrep's count against
another's* has **no legal move left**.

Measured cases (2026-09-03), all with the full lever set exhausted:

| spec | published | realised | exchange required |
| --- | --- | --- | --- |
| `benzene__s01` | B1u:4 B2g:1 B3g:2 Au:2 | +Ag +B2u +B3u, B1u:2 Au:1 | 3 orbitals, cross-irrep |
| `benzene__s02` | Ag:1 B1u:2 B2g:1 B3g:2 Au:1 | no Ag, spurious B2u @ NOON 0.667 | B2u → Ag |
| `benzene__s08` | as `s01` | as `s01` | 3 orbitals, cross-irrep |
| `imidazole__s00` | A′:2 A″:5 | A′:3 A″:4 | MO14(A′) @ NOON 0.019 → MO13(A″), **0.028 Eh apart** |
| `imidazole__s05` | A′:2 A″:5 | A′:3 A″:4 | same pair |
| `butadiene__s00` | Au:4 Bg:4 | Ag:2 Bg:2 Au:2 Bu:2 | 4 orbitals, σ out / π in |

**The `imidazole` case is the sharpest**: the two orbitals that must swap are
*adjacent in energy*, 0.028 Eh apart, with the wanted a″ sitting immediately
**below** the a′ it must replace — and it is still unreachable, because energy
proximity is irrelevant when the move crosses an irrep boundary.

**A common cause on three of them.** `window_pattern.py`, scanning every
contiguous window at **any** `nel`, finds the published set occurs **nowhere** in
any prepped ordering for `imidazole__s01`, `imidazole__s04` and
`butadiene__s00`. In each the published space is the reference's own Rydberg
construction — valence π *plus* diffuse π of the same irrep — and the diffuse
members sit high in the virtual manifold with orbitals of other irreps
interleaved. A published space of that shape is **not a frontier window at all**,
so no energy-ordered cut reproduces it.

**How to apply.** When the realised window differs from the published one by
irrep *composition* rather than by which orbital fills a slot, say so early and
run `window_pattern.py --want` at any `nel` to check whether the set exists
contiguously anywhere. If it does not, the remaining attempts are measurements
for the lever table, not candidate fixes — spend them, record them, and close on
the arithmetic rather than on "this one looks hard".

---

## 9. "TRAH returns above the HF gate 7 of 8 times" — the figure was 7 of 8 and is now 7 of 11

I quoted "7 of 8" as a reason to decline `orbstep TRAH` in roughly a dozen
verdicts across this session. It was true when written and stopped being true
without my noticing, because the declines meant it was rarely run.

**Four TRAH runs, 2026-09-03, all BELOW the gate:**

| spec | ground | vs gate | window |
| --- | --- | --- | --- |
| `benzene__s01` att 8 | −230.8473785 | −0.066 Eh | unchanged |
| `benzene__s02` att 7 | −230.8122541 | −0.031 Eh | unchanged |
| `benzene__s08` att 8 | −230.8548977 | **−0.073 Eh**, deepest of that spec | unchanged |
| `butadiene__s00` att 8 | −155.0003862 | −0.022 Eh | unchanged |

**The figure is 7 of 12** (updated again one tick later — see below). Quote that, or re-derive it, and never carry a base
rate forward across a session in which the lever was mostly declined *on the
strength of that base rate* — the sample stops growing precisely where the
figure matters.

**What all three did do, and it is the more useful fact.** Each found a
genuinely *different* solution — all three shifted the ground configuration to
`222000000` — and each left the realised per-irrep window **untouched**. That is
consistent with everything else measured this session: the window is cut from
the guess by `GuessMode=FMatrix`, and a converger changes which minimum is
reached, not which orbitals the window contains.

So the honest reason to decline TRAH is no longer "it corrupts". It is that
**it cannot move a per-irrep window**, which is the defect in every spec where I
was declining it. That reason is narrower, better evidenced, and does not go
stale.

**Updated 2026-09-03, same session:** `butadiene__s00` attempt 8 landed below the
gate too, making it **7 of 12**. Four TRAH runs, four below the gate, four
different solutions (each shifting the ground configuration), and **four windows
unchanged**. The figure moved twice in three ticks, which is itself the lesson:
a base rate quoted from memory across a session goes stale in exactly the
direction that flatters the decision it was used to justify.

Quote the mechanism instead, which has not moved at all: **TRAH changes which
minimum is reached and cannot change which orbitals the window contains**,
because the window is cut from the guess by `GuessMode=FMatrix` and TRAH does
not change the guess.

---

## 10. `readback.py` gated only the ABOVE-HF side — a −6.3 Eh ground printed "BELOW HF (ok)"

Readback 1 is the check CLAUDE.md calls the one that "nothing else catches",
and it was **half a check**. The code read:

    if d < 0:
        verdict = "BELOW HF (ok)"

so *any* negative difference passed, at any magnitude.

**Found on `c2h__s03` attempt 5 (2026-09-03):** ground **−82.4964881 Eh**
against an HF gate of −76.178080 — **6.3184 Eh below it** — printed
`BELOW HF (ok)` and passed the gate. The run had every other appearance of
health: ORCA terminated normally, CASSCF converged, CI weight 0.90983. Only the
realised space (`{A1:7, B1:1, B2:1}` where attempts 1–4 all matched the
published `(5,2,2,0)`) and the absurd excitation energies (11.99 / 39.93 eV
against 7.4 / 8.4) gave it away — and both of those are readbacks 2–3, which the
run would have reached only because readback 1 waved it through.

A CASSCF ground cannot lie hartrees below HF. CLAUDE.md already records the
signature, for the `CleanUpCoords` case: *"the projected basis stops being
orthonormal and the variational principle stops binding, so energies come back
**below** the true minimum — with clean convergence banners, plausible
excitation energies and correct per-irrep active-space counts."* The tool simply
never tested that side.

**Fixed:** a ground more than `IMPLAUSIBLE_CORRELATION_EH = 1.0` below HF is
reported `SUSPECT` and fails the overall gate. **Validated before use, on real
runs from this sweep** — one known-fail, three known-pass:

| run | ground − HF | verdict |
| --- | --- | --- |
| `c2h__s03` att 5 | −6.3184 Eh | **SUSPECT**, overall FAIL |
| `c2h__s03` att 3 | −0.1079 Eh | BELOW HF (ok), PASS |
| `con__s02` att 4 | −0.1582 Eh | BELOW HF (ok), PASS |
| `glyoxal__s01` att 2 | −0.2053 Eh | BELOW HF (ok) |

`glyoxal__s01` att 2 is the **deepest sound ground in the whole sweep**, so the
1.0 Eh bound sits five times clear of the deepest true correlation and six times
inside the one observed failure. The verdict is deliberately `SUSPECT`, not
`CORRUPT`: it is a hint to check against the spec's own other attempts, not a
classifier issuing a verdict.

**How this happened, and it is worth knowing.** Above-HF corruption is common in
this arm (S51, ~17 Eh) and got a gate. Below-HF corruption is *rarer* and
"below HF" reads as the healthy direction, so the branch was written as an
all-clear rather than as a test. A gate that only checks the failure mode you
have already seen is not a gate.

---

## 11. "The target is not the lowest root of its irrep" — REFUTED on the one spec where it was tested

A previous session's verdict recorded that **66 specs are closed below the
attempt cap, 16 of them on the argument that the published target is not the
lowest root of its irrep, and 12 of those never mention the weights lever
anywhere**. That verdict also wrote out the owed experiment in four steps and
said: *"If that is run and the target still does not form, the closure becomes
earned."*

**It was run on `c2h__s06` (2026-09-03), and the target forms.**

The lowest A2 quartet root **is** the published `4Sigma-(pi_pi*)`. Identified
from attempt 1's own run-local active-MO listing — not carried over between
attempts, which order the active orbitals differently:

    ground  001002222 @0.87454   one unpaired A1 electron -> X 2Sigma+
    A2 root 001102212 @0.47429   singly occ MO4(A1) MO5(B1) MO9(B2) -> A2
            001012221 @0.47429   singly occ MO4(A1) MO6(B2) MO10(B1) -> A2

Against the ground these are `MO9(B2) -> MO5(B1)` and `MO10(B1) -> MO6(B2)`:
two π→π\* singles related by the **B1↔B2 (π_x↔π_y) exchange, at exactly equal
weight**. That is the Σ⁻ signature, and no reference value enters it.

So the state was being computed all along. The defect is the **value** —
SC-NEVPT2 6.276 vs published 7.14, **−0.864 eV** — not the coverage. The spec is
now scored `computed_not_reproduced` where it had been `not_computed`.

**Limitation, stated rather than glossed:** squared CI weights cannot separate a
Σ⁻ from the A2 component of a Δ — both are two-configuration combinations
differing only in a sign the printed weights do not carry. The clean
discriminator is a degeneracy partner in A1, and the published state-average
requests only one A1 quartet root (5.213 eV, 1.06 eV away, so not a partner).
The identification rests on the antisymmetric-pair structure plus the
reference's own positional specification, never on energy proximity.

**What this owes the other 11.** Re-examine each the same way as the ascending
loop reaches them: run the weighting, **re-identify by character in that run**
(reweighting reorders roots *and* active orbitals), and check whether the state
was being computed all along. Do not assume the refutation generalises — it is
one spec of sixteen — but do not let the argument stand unexamined on the other
eleven either.

### 11a. The criterion that separates an earned closure from an unearned one

`c2h__s06`'s refutation did **not** generalise, and checking two more specs the
same tick showed why. The test is **what identifies the lower root**, not
whether the target is absent:

| | `c2h__s06` (refuted) | `ch__s01` / `ch__s02` (upheld) |
| --- | --- | --- |
| lower root identified as | *nothing* — the closure rested on absence | the ²Δ component, **positively** |
| evidence | none; the A1 quartet root sat 1.06 eV away, not a partner | sibling `ch__s00` returns **both** Δ components **8 meV apart** |
| outcome | lowest A2 root **was** the target → scored | lowest root is a different state → closure earned |

**The `ch` verification, all from data already on disk — no new job:**

    ch__s00  NEVPT2  A2 = 2.898   A1 = 2.906   -> 8 meV apart = the 2Delta pair
             (and that spec scores `reproduced`, SC-NEVPT2 2.898 vs 2.959, -0.061)
    ch__s01  NEVPT2  A2 = 2.920   -> ch__s00's A2 to 22 meV: same state
    ch__s02  NEVPT2  A1 = 2.910   -> ch__s00's A1 to  4 meV: same state

A Σ⁻ is A2-only and a Σ⁺ is A1-only, so **neither can produce a degenerate
A1/A2 pair**. The 8 meV pin therefore identifies both `ch__s00` roots as ²Δ
components, and the two siblings return that same state in their single-root
blocks rather than the Σ term each was asked for. Their targets are the *second*
root of those blocks — unreachable without raising `nroots`, which is a control.

**So the criterion for the rest of section 11's list:**

- **Earned** where a sibling spec's own degeneracy pin (or equivalent positive
  identification) names the lower root as a *different* state.
- **Unearned** where the argument is only "the target is not the lowest" with
  nothing named in its place — run the weighting and re-identify by character,
  as `c2h__s06` did.

**And when weights are declined, decline them with a reason.** On `ch__s01`/`s02`
the state-average is three blocks of one root each, so the convention form of
`bweight` *is* the default and only a deliberate deviation would test anything —
and a deviation changes which orbitals the average optimises, not which of two
same-irrep states lies lower. The gaps here are 355 meV and 1.25 eV; no
defensible weighting inverts them.

## 12. The Σ⁺/Δ trap: matching CI configurations is NOT identification, and it has been used as one

**Where it bit.** `c3__s02` rested six attempts and a "held at 6 of 8" closure argument on the
sentence *"Ag root 1's leading configuration is the same pair as c3__s01's Ag root 1"*, concluding
root 1 was the ¹Δ_g component rather than the ¹Σ⁺_g target. The conclusion is right; the route is
invalid, and the invalidity is visible in the printed output:

    c3__s01 Ag root 1 (5.011 eV)   0.25964 [9363] 002000202222   0.25964 [9364] 002000022222
    c3__s02 Ag root 1 (5.226 eV)   0.26166 [9363] 002000202222   0.26135 [9364] 002000022222

For a linear molecule's n²→π*² manifold, ¹Σ⁺_g is **[xx] + [yy]** and the ¹Δ_g totally-symmetric
component is **[xx] − [yy]**. Same two configurations, same weights, opposite sign — and ORCA prints
**squared** weights. Two states differing only in a sign print identically. So "same configuration as
a state I have identified elsewhere" is exactly what these two look like whether or not they are the
same state.

**What does work, and it is free.** The Δ term spans two abelian blocks and must return equal
energies in both. `c3__s01` requests SA(2,0,0,1,…) and returns Ag root 1 at 5.0107 eV against B1g root
0 at 4.9875 eV — degenerate to 0.023 eV, so that pair *is* the ¹Δ_g, on TASK.md's strongest route.
The published 4.985 is then read from the **B1g** component (CLAUDE.md: read a degenerate term from
the non-totally-symmetric block, since every other state of the overall symmetry lives in the
totally-symmetric one) and reproduces at +0.0025.

**Generalise it, because the reference's own construction repeats.** In both `c3` and `c2h` the
publication pairs a Σ spec with a Δ spec whose state-average differs by adding the **partner-irrep**
block, and in both the Δ is read from that partner:

    c3__s01   SA(2,0,0,1,0,0,0,0)   B1g root 0 = 4.9875   published 4.985   REPRODUCED
    c2h__s05  SA(2,0,0,1)  mult 4   A2  root 0 = 6.5905   published 6.561   REPRODUCED

So when a Δ spec is in hand, expect the target in the partner block and use the totally-symmetric
component only as the degeneracy check.

## 13. A ground-multiplicity target consumes one root of its own block — which is why c2h__s03 fails where c2h__s05 succeeds

Same molecule, same published active space (5,2,2,0), same state-average shape SA(2,0,0,1), same Δ
target. One reproduces and one cannot, and the difference is arithmetic, not chemistry:

    c2h__s05  mult 4   A1 root 0 = 5.0752   ⁴Σ⁺
                       A1 root 1 = 6.6088 } DEGENERATE to 0.018 eV = the ⁴Δ
                       A2 root 0 = 6.5905 }
                       mult 2 A1 root 0    <- the doublet ground, in its OWN block

    c2h__s03  mult 2   A1 root 0 = the GROUND itself
                       A1 root 1 = 7.3930   ²Σ⁺ (the state c2h__s01 reproduces at 7.5623)
                       A2 root 0 = 8.4059   -- 1.013 eV away, so NOT a degenerate partner

When the target multiplicity differs from the ground's, the ground sits in a separate block and both
roots of the target block are excited states — room for the Σ **and** the Δ component. When the
target multiplicity IS the ground's, root 0 is the ground and only one excited root remains; the Σ
takes it and the Δ's component is root 2, outside the published window. Reaching it is a resize.

**Check this before diagnosing a Δ spec as mis-converged.** The tell is a same-molecule sibling with
the same SA shape at a different multiplicity that reproduced. And the degeneracy test settles it in
both directions at once: a component cannot exist without its partner, so if the only excited root of
one block and the only root of the other are far apart, *neither* is a Δ component.

## 14. An all-one-irrep active space: symmetry blocks the space it was turned on to select

`imidazole__s01` and `imidazole__s04` both publish AS **(0,9)** — nine a″ orbitals, zero a′ — with
SA(3,0). Every orbital source returns {A′:5, A″:4}:

    ORCA's own default guess (×2)   {A':5, A":4}
    guess_sym                       {A':6, A":3}, +0.0128 Eh ABOVE the gate, CI 0.99958
    guess_nat                       {A':5, A":4}
    guess_rlx                       {A':5, A":4}, did not converge, CI 0.98926
    self-reseed, bweight 1,3        {A':5, A":4}

The guess run's own listing says why: the a″ orbitals nearest the frontier sit at global MO **13, 16,
17** (occupied π) and **22, 25, 28, 33, …** (virtual), with a′ orbitals interleaved at 14, 15, 18–21,
23, 24, 26, 27. The published space is *the nine lowest a″ orbitals*, which **cannot be a contiguous
window at any nel** — `window_pattern` says so categorically over 322 orbitals in every ordering.
Assembling it means exchanging five a′ for five a″, which is cross-irrep and forbidden under
`! UseSym`.

**The escape is specific to a single-irrep space and is worth stating precisely.** In Cs, a″ ⊗ a″ =
A′, so an all-π window **can only build A′ states** — it is physically incapable of producing an A″
state. The publication's SA(3,0) is therefore reproduced exactly by three symmetry-free roots, and
`submit_nosym.py`'s standing refusal (*"nothing labels the flattened roots"*) does not apply, because
the space itself does the labelling. Without `! UseSym` the exchange becomes an ordinary rule-D
rotation (manual 2.20.7), and the targets are named by composition: every atom of this geometry is at
z = 0.00000000 and the symmetric run reports `Root mean square distance .... 0.000000000000000 au`,
so π = pure p_z in both frames.

**Two disciplines this route must keep.** The MO indices must be measured in a **symmetry-free**
`! moread noiter` probe of the same `.gbw` (readback 4 — indices are run-local; a probe performs no
chemistry and does not consume an attempt). And readback 3 is gone without symmetry, so its
replacement is `LOEWDIN REDUCED ACTIVE MOs` showing every active orbital p_z-dominant — which is a
direct measurement of the published space rather than a count merely consistent with it.

## 15. Section 5's sibling-donor exception is now refuted TWICE, on the same molecule, in one tick

Section 5 recorded nine self-reseed nulls and kept an exception: *"A sibling-donor reseed is a
different experiment — it feeds a density whose per-irrep assignment differs from the recipient's
own."* Both halves of the pair are now measured, from the **same donor** into two recipients asking
**different** questions:

    glyoxal__s01 att 3   donor glyoxal__s00 att1 {Ag:4,Au:2,Bu:4,Bg:2}   -> {Ag:5,Au:2,Bu:4,Bg:2}
    glyoxal__s03 att 3   the same donor                                  -> {Ag:5,Au:2,Bu:4,Bg:2}

Both returned the **recipient's own guess_nat window**, neither the donor's. `s01` needs a third Bg
and `s03` a fifth Bu, so the donor was genuinely asked two different things and gave one answer. The
exception does not survive: `GuessMode=FMatrix` rediagonalises an operator built from the fed-in
orbitals' **energies** (manual 2.20.2), and on this molecule that re-derivation lands on the same cut
whatever density supplies the energies. Self and sibling reseeds are null for the same reason.

## 16. TRAH REPAIRED an S51 Ag-free corruption — the base rate I was quoting against it was the wrong statistic

`benzoquinone__s03`, attempt 8 of 8. Seven runs, three prepped guess orderings, two converger
families and a verified per-root reweighting all returned a ground **14.7 to 17.1 Eh ABOVE** the HF
gate with the published per-irrep counts intact. `orbstep TRAH` converged (`TRAH setting` block, then
`CASSCF CONVERGED AFTER 30 CYCLES`) at **−379.4476260 Eh = 0.0794 Eh BELOW** the gate, CI weight
0.84426, space still {B1u:3, B2g:3, B3g:1, Au:1}. First sound run on the spec.

**Why the base rate misled.** This arm's figure — 8 of 13 TRAH runs at or above the HF gate — was
used all session as a reason to decline the lever, including on specs where I said so explicitly.
Here it was the wrong statistic, and the submission said so in advance: *every other route on this
spec was already 15–17 Eh above the gate, so TRAH's characteristic failure mode cost nothing that had
not already been paid.* A pooled base rate cannot see that the population it was measured on excludes
the case in front of you. The mechanism matched too — the diagnosis was an optimiser walking 17 Eh
uphill from a sensible start, and TRAH is a trust-region method that constrains the step by
construction.

**The narrow claim to carry forward, not a general rehabilitation.** On an S51 Ag-free space where
every guess and every SuperCI-family converger returns a corrupt solution, TRAH is worth an attempt,
because the corrupt baseline makes its failure mode free. Testable on the other Ag-free specs. Before
this, S51 had two mechanisms closed by measurement (state-average weighting, refuted on
`benzene__s05`; `%Sym SymRelaxSCF True`, refuted with engagement proven on three specs) and **no
recorded repair at all**.

Scored `computed_not_reproduced`: SA-CASSCF 7.4017 (+0.8757), SC-NEVPT2 4.4090 (−2.0220). Caveat on
the record: our PT2 correction is −2.993 eV against the reference's −0.095, a 110 mEh differential —
an intruder-state shape — so the CASSCF and NEVPT2 residuals are not two views of one error.

## 17. An orbital ENERGY is not an identifier — the `.mp2nat` carries the SCF energy column

Nearly sent a five-orbital rotation to five wrong orbitals on `imidazole__s01`/`s04`.

g.out's SCF `ORBITAL ENERGIES` table carries an `Irrep` column, and reading the a″ orbitals off it
gives MO 13, 16, 17 / **22, 25, 28, 33**. Those specs seed from the **`.mp2nat`** — the MP2 natural
orbitals, a different set. ORCA carries the SCF energy column over into the natural-orbital listing:

    SCF ORBITAL ENERGIES   MO18  E = 0.020996   OCC 0.0000   Irrep 16-A'
    .mp2nat, read back     MO18  E = 0.02100    occ 0.06877  100% out-of-plane -> a"

Same index, same energy to five decimals, **opposite symmetry**. The occupation column is the tell
(natural occupations are fractional; SCF's are 2.0000/0.0000) and it is easy to skim past. This is
readback 4 in a shape the rule does not spell out: matching *energies* across two listings is not
evidence they are the same orbitals.

**The classifier that settled it, and why it validates itself.** For a molecule planar in xy, every
orbital is pure a′ (even under z → −z) or pure a″ — no third possibility, no threshold to pick. Sum
the odd-in-z Löwdin rows (**pz, dxz, dyz, f0, f+2, f−2**) against the even-in-z ones (s, px, py, dz2,
dx2y2, dxy, f+1, f−1, f+3, f−3). Over MOs 8–50, all 43 came out ≥99.2% on one side and 0.0% on the
other, **not one intermediate value**. That bimodality IS the known-pass/known-fail check CLAUDE.md
requires before a derived classifier is quoted — a misclassification would appear as an intermediate.

**And a `pz`-only score is not good enough.** It gives MO32 = 50.5%, MO33 = 32.5%, MO36 = 34.8%,
reading as "mixed σ/π", which is impossible in a planar molecule; the missing weight is in dxz/dyz/f,
which are a″ too. The cruder score would have rejected three of the nine target orbitals.

Measured set: a″ at **13, 16, 17** (occupied, nat occ ~1.9) and **18, 19, 29, 32, 33, 36** (virtual),
i.e. nine orbitals and **nel = 6** — the published space and electron count derived without reference
to any published number.
