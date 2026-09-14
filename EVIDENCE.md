# CASSCF Decision Agent — Evidence Record

This file is the **evidence base** behind `CLAUDE.md`. It is a support file: it
is NOT loaded into context every session, and `CLAUDE.md` is. The agent reads
actionable rules while deciding, and comes here only when it needs to know *why*
a rule says what it says — or whether a claim has been measured, merely
inferred, or actively refuted.

**How to use it.** Rules in `CLAUDE.md` carry pointers of the form
`[evidence: EVIDENCE.md#anchor]`. Search this file for that anchor.

**This file does not restate policy.** Every section records what was
*measured* — the observation, the numbers, and what they establish. What to do
about it lives in `CLAUDE.md` and nowhere else. A section here names the rule it
supports in one line and then stops talking about the rule.

That separation is load-bearing, not tidiness. This file previously carried a
full second copy of the policy with evidence interleaved through it, and the
copy drifted: it still routed decisions to `logs/decisions.csv` after the audit
trail moved to `runs/<mol_id>/verdict.md`, and it still listed early give-up
conditions ("the same diagnosis recurs 3 times") after `CLAUDE.md` had replaced
them with `attempt >= max_attempts` **and nothing else**. A duplicate that
disagrees with the policy is worse than no duplicate, because it reads with the
same authority. If a passage here starts telling you what to do, it is drifting
back and should be cut.

**Standing of a claim matters more than its presence here.** This record
deliberately keeps refuted and retracted claims visible, because knowing that
something was tested and failed is worth as much as knowing it worked — and
because a claim quietly deleted tends to get re-derived and re-tried. Where a
passage says a mechanism is NOT understood, or that an explanation was refuted,
that standing is part of the finding. Do not promote such a passage into a rule.

**Sections not referenced by an anchor** are measurements worth keeping that
`CLAUDE.md` states without a pointer. They are findings, not orphans.

---

# Working method

<a id="one-method-over-many"></a>
## one-method-over-many

*Supports: "There is no universal method. Deciding per molecule IS the task."*

**Every sweep in this repo that was run as one method over many molecules
failed, and each failed on a different subset.** Three, by the shape of the
failure:

- a **frontier-filled** space (count requested, ORCA fills from the frontier)
  silently got the wrong orbitals;
- an **AO-targeted** space (AVAS) was too small for one class of system and too
  large for another;
- an **occupation-ordered** space (correlated natural orbitals) suited some
  molecules and scattered on others.

In each case the method itself was fine. Applying it universally was not, and
the expense is that it always *half*-works — so it keeps looking like it needs
one more patch rather than like the wrong question.

**The second-order version is just as wrong and harder to spot:** a **rule that
selects the rule** ("if the space is contiguous use method A, else method B").
That is still one procedure over all molecules, one level up, and it has the
same failure shape.

# Readbacks

<a id="trah-output-parsing"></a>
## trah-output-parsing

*Supports: step 5's four convergence banners and the `N(occ)` fallback.*

**ORCA 6.1 signals CASSCF convergence four different ways, and matching only the
first makes a genuinely converged run parse as failed.**

| phrasing | printed by |
|---|---|
| `THE CAS-SCF ENERGY   HAS CONVERGED` | energy criterion, ETol |
| `THE CAS-SCF GRADIENT HAS CONVERGED` | gradient criterion, GTol |
| `THE CASSCF CALCULATION HAS CONVERGED` | older versions |
| `CASSCF CONVERGED AFTER <n> CYCLES` | **TRAH only**, as a SUCCESS banner, with none of the other three anywhere in the file |

Any of the four counts; `parsing.CASSCF_CONVERGED_RE` matches all of them. The
failure case is an iteration count hitting `maxiter` with none present. A run
that reached NEVPT2 necessarily converged — ORCA refuses to start PT2 otherwise
— so NEVPT2 output contradicting a "not converged" verdict means the parse is
wrong, not the run.

**The TRAH form is not exotic, and the mis-parse is quiet.** Rule C's escalation
switches `orbstep` to TRAH, so this policy reaches that output style *by being
followed*. A run that converged and ran NEVPT2 to completion then parses as
failed, and the ladder proposes escalating `orbstep` again rather than reading
the result it already has.

**TRAH also prints no `N(occ)=` line at all**, which silently disables *every*
occupation-based check in the ladder — a converged run judged on no occupation
evidence whatsoever. The occupations are not missing, only that summary line.
`parsing` falls back to the `Determined orbital ranges:` block, which every
orbstep prints, and slices those MOs out of the LOEWDIN populations already
parsed.

That range is the right anchor precisely because it is **declared, not
inferred**. Filtering instead for occupations that merely *look* fractional
would drop an active orbital pinned at exactly 2.0000 or 0.0000 — which is the
rule-D spectator case — and misalign the whole window.


<a id="ci-weight-outlier"></a>
## ci-weight-outlier

*Supports: readback 2, "judge the ground CI weight against that molecule's own
healthy runs, not an absolute threshold".*

**A non-correlating space can carry the exactly requested `(nel,norb)` and sit
comfortably below HF.** Measured on one molecule: a calculation with the
requested space intact came back with its ground weight at **0.99** against
**0.86–0.88** for sound runs of the same molecule. Nothing else flagged it —
the space was right by count, the energy was below HF, the banner was clean.

The signal is the outlier within a molecule, not the number itself. That is why
this check is stated relatively: 0.99 is unremarkable in isolation, and decisive
against that molecule's own 0.86–0.88.

<a id="near-miss-bias"></a>
## near-miss-bias

*Supports: readback 3, "a near-miss on energy is not evidence the space was
close to right".*

**The wrong space produces the BETTER-looking number, repeatedly and in the
same direction.** Tracked across a batch of runs whose per-irrep space was
deliberately corrected and re-scored, **every** corrected case moved the error
*away* from the reference relative to the deviating space it replaced.

So the deviating space's small, plausible-looking residual was not a partial
success being refined — it was a coincidence, and the corrected space's larger
residual was the honest number. The bias is one-directional and measured, which
is what makes it dangerous: an error already inside an acceptable band is drawn
from exactly the population this pattern hides inside.

---

# Rule C — convergers

<a id="converger-failure-directions"></a>
## converger-failure-directions

*Supports: rule C's "TRAH to converge, SuperCI_PT to finish".*

**The two convergers fail in opposite directions, so neither is a global
default.** From outside they look identical — no converged banner, an iteration
count at the ceiling, a job that dies on the wall — and they take opposite
fixes.

**TRAH will not stop when it is already converged.** It imposes its *own*
gradient-norm threshold of **1.00e-05**, printed in its `TRAH setting` block and
25x tighter than CASSCF's own **2.50e-04** (printed as `Orbital gradient
convergence`). A block that plateaus between the two iterates toward its
500-macro ceiling on converged orbitals and never reaches NEVPT2 — burning the
entire walltime and producing no excitation energies from a wavefunction that
was already good. Expect this on a noticeable minority of blocks, not as a
rarity. Manual 3.13.3.2 documents **no settable CASSCF-TRAH tolerance** ("no
need to play with any input parameters"), so there is no keyword to reach for.

**SuperCI_PT (the default) converges too slowly on hard cases** and exhausts
`casscf_maxiter`, reaching `MACRO-ITERATION 500` with dE still an order of
magnitude above `etol`, at which point ORCA aborts with "This wavefunction IS
NOT FULLY CONVERGED".

**What the restart is worth.** Dropping `orbstep` and restarting from TRAH's own
orbitals under the default SuperCI_PT — changing nothing else — has turned a
full-walltime timeout into a job of tens of minutes to a couple of hours. An
order-of-magnitude saving, and the difference between a result and no result.

**SuperCI_PT is also the documented choice wherever active occupations sit at
exactly 2.0 or 0.0** (manual 3.13.3.1: it "is robust with respect to orbitals
that are exactly doubly occupied or empty", while SuperCI/DIIS/KDIIS "can
struggle" with them). A rule-G Rydberg space is defined by orbitals at NOON ~ 0,
so reaching for TRAH there by reflex is backwards.

# Rule D — rotation, AVAS, guesses

<a id="rotation-mechanics"></a>
## rotation-mechanics

*Supports: rule D's `MOREAD` requirement and the within-irrep restriction.*

**A cross-irrep rotation under `! UseSym` corrupts silently, and only the energy
shows it.** Measured on a D2h case: all four swaps crossed irreps (B1u↔Ag,
Au↔B2u, B3g↔B3u), the CASSCF **converged normally**, and the total energy came
out **16.6 Eh ABOVE the corresponding HF energy** — variationally impossible,
and the only symptom until an energy was read.

The trap inside the trap: that run's per-irrep active-space counts came out
**exactly matching the target**, precisely *because* orbitals had been moved
between irrep blocks. A check written to confirm the space was correct reported
the corruption as a success. A per-irrep count is therefore not evidence that a
symmetry rotation worked; only an energy is.

It follows that a rotation cannot change the per-irrep *distribution* at all —
that distribution is fixed by which irreps the frontier orbitals occupy, and
within-irrep swaps only reorder inside each block.

**Rotating a converged set is measurably different from rotating a fresh
guess.** The same rotation pairs applied with `MOREAD` moved the intended
orbitals; applied to a fresh guess they moved different ones and landed in a
different, worse solution. That is why "only from a converged `.gbw`" is a hard
requirement rather than good practice — and the mechanism is that ORCA runs no
separate SCF for a CASSCF job, so nothing re-converges the orbitals between the
rotation and the CI.

<a id="avas-construction"></a>
## avas-construction

*Supports: rule D's AVAS syntax and sizing notes.*

**The `tol` threshold is rarely the lever it looks like.** For a well-defined
space the P-matrix eigenvalues separate by two orders of magnitude — measured
at ~0.99 for every selected orbital against ~0.003–0.01 for the next one — so
any threshold in between gives the identical answer. A space that comes back
too small is almost always too FEW TARGETS, not too high a `tol`.

**AVAS is the standard repair for "right space, hartrees above HF".** Where a
small window realises the intended per-irrep counts exactly and still sits Eh
above HF, the fault is in the **inactive** occupations, which no active-space
keyword reaches. On one molecule three different guesses gave either an abort
or the *same* wrong solution, which is what establishes that the guess ordering
was not the variable there. Building the space by naming its atoms and orbital
type instead of by taking a window has repaired this every time it has been
tried, moving the ground from hartrees above HF to tens of mEh below and
deriving the intended `(n,o)` unaided in each case.

**On a conjugated ring where index rotation had failed four different ways**,
AVAS derived the π space unaided, with clean paired occupations, and reproduced
an independently published excitation energy to three decimals.

**A lone pair cannot be given its own AVAS `system`.** It is doubly occupied
and non-bonding, so targeting it in isolation offers the SVD only occupied
orbitals and it returns no virtuals. ORCA refuses outright — `AVAS WARNING: For
a singlet system (mult = 1) there have been NO VIRTUAL ORBITAL selected by
AVAS!` — and the run dies building the CAS space. Per-system `norb`/`nel` does
not rescue it.

**The `2|A|` bound is a hard ceiling, not a sizing convenience.** A ring
contributes at most one minimal-basis p-type AO per named centre, so naming
every conjugated atom still caps the derivable space at one pair per atom.
Where the intended space wants more π orbitals than the ring has atoms, AVAS
**shrinks** to what the minimal basis offers rather than erroring — producing a
smaller, internally consistent space that is not the intended one. Distinct
from "AVAS cannot reach diffuse orbitals": this is a cap on orbital *count* for
any character, valence included.

<a id="avas-drift"></a>
## avas-drift

*Supports: rule D's AVAS-drift remedy and the unconditional space-survival
check.*

**The space is built correctly and then lost during optimisation.** Measured
across several molecules and cured in every case the remedy was applied to.
This is the dominant failure of AVAS in practice and it is invisible to every
energy-based check.

The shape: AVAS derives the intended space — P-matrix eigenvalues separating by
two orders of magnitude, derived `(nel,norb)` matching the citation unaided —
hands it to CASSCF, and the orbital optimiser rotates one active orbital out
and pulls a different one in. The converged space is not the space constructed.

The drift has taken more than one shape: a targeted π orbital replaced outright
by a heteroatom lone pair; a targeted p-type orbital collapsing to essentially
zero weight on the atom it represented, with an s- or d-type contaminant taking
its place; and, in the most severe case observed, two orbitals lost from a
single π space at once, with both displaced π orbitals found sitting inactive
just below the window — which is where to look to confirm an exchange rather
than mere contamination.

**Why it is dangerous rather than annoying.** The drifted wavefunctions are
*healthy* — comfortably below HF, plausible CI weight. What changes is **which
state you compute**: in the lone-pair case the excitation starts from the
recruited lone pair instead of the intended π system, so the state's character
is wrong while nothing in the run's own diagnostics says so.

**The drift is chemically motivated, not numerical noise.** The optimiser
minimises the state-averaged energy, so an orbital that correlates better for
the averaged states gets pulled in. In the lone-pair case observed, the
recruited orbital was exactly what a *different* spec on that same molecule
deliberately puts in its own active space — which is why it recurs specifically
on heteroatom rings.

**The cure, effective in every case tried:** `orbstep SuperCI` + `switchstep
DIIS` + `ShiftUp 2.0` + `ShiftDn 2.0`. In every case the ground state also came
out substantially deeper, so this is not a trade of accuracy for stability. In
the sharpest case, the drifted run's reported target and the cured run's
differed by far more than any plausible reassignment could explain, on identical
`nel`/`norb`, with the cured ground substantially lower — variationally
impossible unless the two runs found different solutions, which is itself
independent evidence a space had been lost.

**The mechanism is NOT understood, and this must not be overstated.** ORCA
prints the subspace separations `Ext-Act` and `Act-Int` every iteration, and
manual 3.13 says they should be positive and above 0.2 Eh, which "will help the
program to preserve your active space composition throughout the iterations".
Every drifted run observed showed them **negative**, so they are a real
*correlate*. But **every cured run's converged separations stayed negative too,
while the space held anyway** — so making them positive is not what fixes it.
Multiple refutations, none ambiguous. Use the remedy; do not repeat the
explanation.

**One arm of the mechanism IS settled, by a run that failed.** The shift alone,
with no converger change, was run on one drifted case: `ShiftUp/ShiftDn 2.0`
under the **default SuperCI_PT**, everything else identical. It did not merely
fail to hold the space — it **did not converge at all**, exhausting `maxiter
500` and ending on ORCA's own `This wavefunction IS NOT FULLY CONVERGED`. So
the shift is **not sufficient** and the converger change does real work. What
remains untested is `orbstep SuperCI / switchstep DIIS` with **no** shift.

**Why the survival check must run unconditionally.** Drift produces a
wavefunction that looks entirely healthy from every other signal (below HF,
plausible CI weight, clean banner), which is exactly why it went undetected
across several molecules until read back by hand well after the fact. Checking
only "when something else already looks wrong" misses it by construction,
because nothing else does look wrong.

**A cured space can still be the wrong answer.** One cured case came back with
its space correct and its only excited root polarised along the wrong axis
against the reference's stated symmetry — a mis-pairing to refuse, not an
accuracy failure to record.

**Triplet targets: run both multiplicities in ONE job.** A triplet-only block
reports gaps from its own lowest triplet rather than excitations from the
singlet ground, and its lowest root sits above closed-shell HF by construction,
so the HF gate becomes *inapplicable* rather than failed. Joining the blocks
also puts singlet and triplet in **one orbital set**, which is what makes a
configuration comparison between them legitimate at all. Measured: on one
molecule, matching a triplet root against a *sibling run's* singlet CI string
selected a different root than matching within its own job did. Both runs were
the same molecule at the same active space, both cleanly converged, and their
singlet was demonstrably the same state by polarisation and oscillator
strength — but the CI string differed because the NOON ordering had exchanged
two orbitals. A textbook instance of readback 4.

<a id="avas-symmetry-chain"></a>
## avas-symmetry-chain

*Supports: rule D's "AVAS cannot combine with symmetry, and chaining does not
rescue it".*

ORCA refuses the combination outright: *"AVAS cannot be used with point-group
symmetry at the moment. Sorry!"* Chaining does not rescue it — AVAS orbitals fed
into a later `UseSym` run are discarded and the space re-derived from the
frontier. The mechanism matters because it says what *does* work: ORCA warns
that symmetry was requested but the input `.gbw` was not written with it, then
falls back to `GuessMode=FMatrix`, which builds an effective Fockian from the
guess density and *diagonalises* it in the symmetry-adapted basis — necessarily
reordering by orbital energy and discarding the prepared ordering.

**`GuessMode = CMatrix` was the one configuration that could have rescued the
chain, and it was tested: it does not.** Feeding a fully characterised AVAS
space into a `! UseSym` run with `GuessMode CMatrix` returned a **rebuilt**
space, with the ground rising from below HF to *above* it and both low roots at
CI weight 1.000 (single determinants). Since CASSCF is variational, an
optimisation starting from the source space could not have raised the energy
above HF — so the starting point was not that space. ORCA raised no symmetry
complaint and assigned irreps cleanly, so this is a verdict on the guess mode
itself, not on the separate symmetry-adaptation obstacle. **The route is
closed.**

The surviving requirement is not "no symmetry" but that **the orbitals fed in
must themselves have been generated under symmetry**. Natural orbitals qualify;
AVAS does not.

<a id="guess-swap-base-rate"></a>
## guess-swap-base-rate

*Supports: rule D's "measure the base rate before defaulting to a guess swap".*

**Tracked systematically across a batch of same-type deviations, the guess swap
moved the per-irrep distribution in roughly one case in nine.** Most of the rest
showed no movement at all — the distribution came back identical, meaning the
guess was never the variable for that space — and a further fraction aborted
outright under the swapped guess.

One spectacular repair earlier can make the swap look like the general answer to
a per-irrep deviation. Measured against a tracked set, it is not.

Three bounding observations, each from a case that cost something:

- **It is not a molecule-level preference.** Two calculations on the same
  molecule differing only in which states they average have wanted *opposite*
  guesses; and the identical swap has repaired one calculation while doing
  nothing to its sibling.
- **Acceptance is the realised space, not the energy.** Neither ordering
  guarantees both a sound energy and the wanted space, and they can differ on
  which they give: one ordering landing the intended space while sitting
  hartrees above HF, the other a sound energy on the wrong space. A swap judged
  on energy alone has been recorded as a cure while destroying the space it was
  meant to protect.
- **Under `! UseSym` it is the only lever on the per-irrep distribution.** A
  within-irrep rotation cannot change per-irrep counts and a cross-irrep one
  corrupts silently (see [rotation-mechanics](#rotation-mechanics)).

<a id="actconstraints"></a>
## actconstraints

*Supports: rule D's "`ActConstraints` is a diagnostic, not a repair".*

**Measured: it does not return a usable number, on either a two-stage `MOREAD`
or an AVAS construction.** Set on a drifted space it has aborted every time
tried — exhausting `casscf_maxiter`, or ending on ORCA's own `Convergence
Failure`.

That is not a malfunction: aborting is what the keyword is documented to do when
the composition changes and the constraint bites. Its abort *is* the "yes" to
"did this space drift?", reached without reading a single Löwdin population. It
does **not** validate a starting rotation — it constrains what happens after
one — so it is no protection against the cross-irrep error above. Note the
default is `2` (natural orbitals) under SuperCI, so setting it changes the
optimiser's behaviour and not merely its bookkeeping.

<a id="fresh-guess-penalty"></a>
## fresh-guess-penalty

*Supports: "never solve an enlarged active space from a fresh guess when
converged orbitals for a smaller one exist".*

Pre-loading a bigger space and starting cold lets the optimiser settle into a
different, worse minimum — **routinely on something like half the molecules it
is tried on, and by tens of mEh**, which is variationally impossible for the
same space unless the two runs found different solutions. Reseeding from the
converged `.gbw` and changing nothing else recovers most of that gap.

**The diagnostic trap this creates.** Comparing ground-state energies across two
runs is only variational if `nel`, `norb` **and** `nroots` match. A different
state-average optimises different orbitals, so a higher energy under a wider
window is not evidence of a worse minimum — a molecule can look tens of mEh
worse purely because it was averaged over different states. Reseeding is the
clean test: if it recovers energy the minimum was bad; if it reproduces the same
number to nine decimals the difference was the state-average.

**A reseed's recovered energy is itself a measurement.** Reseeding two
same-size attempts from each other's converged orbitals and checking how much
of the gap transfers distinguishes two cases that look identical from outside:
if the gap closes, they were the same solution at different quality and the
reseed is a genuine repair; if only a small fraction closes, they are different
minima each locked in by its own construction, and the better energy is not
reachable from the worse attempt's orbitals at all. Judge by the *fraction*
recovered, not by whether the reseed completed.

**Compare like with like: CASSCF against CASSCF, never against NEVPT2.**
Reading a CASSCF total energy from one attempt against a NEVPT2 total energy
from another manufactures an apparent state-switch out of arithmetic: the gap
between the levels is the dynamic-correlation correction, around a hartree for
an ordinary organic — far larger than any real state-switch, which is tens of
mEh at the same active space.

<a id="shell-floor"></a>
## shell-floor

*Supports: rule D's `MIN_ORBITAL_SHELL_WEIGHT_PCT` = 30%.*

**The floor is 30%, not 50%, because of sp hybridization.** A Löwdin
decomposition splits an sp hybrid ~50/50 s:p, so at a 50% floor every σ bonding
orbital in a linear sp system sits *exactly on* the threshold and a few points
of ordinary numerical scatter decides whether it gets flagged — a coin-flip
false positive on a legitimate orbital, and sp systems are common. The
separation actually needed is between an sp hybrid (~50% p) and the
s-dominated contaminant the check exists to catch (~12% p). 30% sits between
them with ~20 points of margin on each side:

| orbital | p-character | verdict |
|---|---|---|
| s-dominated contaminant | ~12% | flagged |
| sp hybrid σ | ~50% | safe |
| sp² | ~67% | safe |
| pure π | ~96% | safe |

**Known limitation of the weight-based form:** a genuine s-type lone pair (~10%
p) in a strongly p-dominant space is flagged too, and it is legitimate. The 70%
space bar filters the common mixed spaces — a carbonyl σ/π/n space pools to
~60% p and never qualifies — but a large π space carrying one n orbital can
clear it.

Symmetry removes this failure mode outright: a lone pair is a′ in a planar
molecule, so a space declared as the a″ π system never contains it and the check
has nothing to fire on.

<a id="leave-one-out"></a>
## leave-one-out

*Supports: rule D's atom check — leave-one-out, and the per-element-pair
covalent radius table.*

**Leave-one-out is what makes the atom check work, and it was not obvious.**
Pooled over the whole space, a real spectator clears the core threshold on its
own weight — measured, a methyl carbon 4.3 Å off the chromophore carried 18.4%
of pooled weight against a 5% bar — lands in the core, and renders everything
trivially allowed. Excluding the orbital under test drops that same atom to 0%
and the check fires correctly.

**Bonding cannot use one global distance.** A 1.9 Å cutoff does not recognise
Cu–Cl or Zn–S (both ≈ 2.07 Å) or Al–C (≈ 1.96 Å). In a diatomic that is fatal —
the core collapses to a single atom and the bonding partner's own orbitals read
as remote. Radii scale with the elements involved, so the test has to as well; a
per-element rule still correctly refuses two carbons para across an aromatic ring
at 2.79 Å.

**`expected_active_atoms` has a delocalization trap.** All three dimensions
derive from a *single dominant* Löwdin row per orbital. For a localized orbital
that is meaningful — a spurious H-1s spectator is genuinely ~68% one hydrogen,
the case the check was built for. For a **delocalized** orbital it is not: a π
orbital spread over six equivalent ring carbons at ~16.5% each has its "dominant
atom" decided by which one landed a few tenths of a percent higher. Verified:
the assigned atom varies arbitrarily per MO, and declaring a *subset* of a
conjugated system makes the check flag a perfectly good π orbital and rotate it
out. Element and shell are immune — every row is the same element and shell, so
the dominant pick does not matter; only the atom dimension is sensitive.

The sensitivity is a symmetry problem in disguise: atoms equivalent *by
symmetry* have no "dominant" one, which is why noise decides it.

**Why the element check is summed weight, not the largest single row:**

| | largest single row | total weight |
|---|---|---|
| real H-contaminated carbonyl orbital | `H s` (36%, over another H at 32%) | **32%** declared → flagged |
| aromatic π orbital over equivalent ring carbons | dominant atom decided by negligible noise | declared character dominates → clean |

The real contaminated case sits at 32%, well clear of the 50% floor.

---

<a id="high-spin-uno-ordering"></a>
## high-spin-uno-ordering

*Supports: rule D's third guess ordering, high-spin UHF natural orbitals.*

**Why it is a different object, not a third swap.** Every other ordering in rule
D is built from a **ground-spin-state** calculation — energy-ordered RHF/UHF, MP2
natural orbitals relaxed or unrelaxed, `SymRelaxSCF`. So "both orderings are
spent" means both *ground-state* orderings.

**The motivating failure, stated by the authors of the scheme.** Bao & Truhlar
(*JCTC* **2019**, 15, 5308): the desired orbitals "are not well optimized in a
ground-state calculation, and therefore, the orbital energies are in a wrong
order for use in excited-state calculations, or the desired orbital is not even
present." They add that **"some needed Rydberg orbitals can also be occupied in
a HS state"** — which is why this ordering touches rule G as well. A high-spin
UHF promotes electrons into exactly those orbitals, so its natural orbitals
carry them.

**Standing:** a named lever, not a cure. Judge it on the same acceptance
condition as every other ordering — the realised space read back, never the
energy — and expect the same low base rate as
[the swap measured above](#guess-swap-base-rate).

<a id="chemical-intuition-sizing"></a>
## chemical-intuition-sizing

*Supports: the sidecar's chemical-intuition fallback — "state the intuition as
target ORBITALS and let AVAS derive the count".*

**Two ungrounded spaces are not equally auditable.** "CAS(8,7) looked right" is a
bare number. "The π system spans these six atoms, so the target AOs are their
perpendicular p orbitals" is a chemical claim that *produces* a number, and it is
checkable three ways the bare count is not:

1. **Reproducible** — another run naming the same orbitals gets the same space.
2. **Checkable at attempt 0** — the derived `(n,o)` can be compared against
   ordinary electron counting before anything is submitted, rather than six
   attempts later.
3. **Propagates into the other checks** — the claim is recorded as an AO list, so
   `expected_active_elements` and rule D's element/shell/atom checks follow
   directly from it instead of being invented separately.

**It does not upgrade the grounding.** Deriving rigorously does not make the
space cited: `grounded_in` stays `[]` and `grounding_type` stays
`chemical_intuition`. What changes is that the judgement becomes one another
chemist can audit from the same output. See
[fitting-to-answers](#fitting-to-answers) for the opposite case — a parameter
chosen to reproduce an expected answer, which is not auditable at all.

<a id="composition-check-calibration"></a>
## composition-check-calibration

*Supports: rule D's element check (50% floor) and the `expected_active_atoms`
delocalization trap.*

**Element, not shell; summed, not dominant-row.** The two cases that fix the
form of the test:

- a real H-contaminated carbonyl orbital has `H s` as its **largest single
  row**, but sums to only ~**32%** declared character — flagged, correctly;
- a delocalized aromatic π orbital has its "dominant atom" decided by noise, but
  sums to **overwhelmingly** declared character — clean, correctly.

A dominant-row test gets the first right and the second wrong. Summing over
declared elements gets both.

**50% is deliberately permissive** — majority declared character passes. The
check exists to catch an orbital built *more* from undeclared than declared
atoms, not to enforce purity.

**Never inferred by majority vote over the space's own orbitals.** A small
deliberate space can legitimately have its true chromophore atom as a minority
by count, so a vote would ratify a contaminated space using the contamination.
`expected_active_elements` records what was *claimed*, and the check compares
result against stated intent.

**The `expected_active_atoms` delocalization trap, verified.** All three
optional dimensions derive from a *single dominant* Löwdin row. For a localized
orbital that is meaningful — a spurious H-1s spectator really is ~**68%** one
hydrogen. For a delocalized one it is not: across the MOs of a π system over
equivalent ring carbons the assignment varies arbitrarily per MO, so declaring a
*subset* of a conjugated system flags a perfectly good π orbital.

This is a symmetry problem in disguise — atoms equivalent by symmetry have no
dominant one. Under `! UseSym` the irrep answers the question the dominant atom
cannot.

<a id="bond-order-vs-radius-table"></a>
## bond-order-vs-radius-table

*Supports: rule D's atom check, and the note that ORCA already prints a bond
list.*

**ORCA prints two thresholded bond lists on every run here, by default**, each
already the shape the atom check builds by hand from Cordero radii:

| print | quantity | manual | threshold keyword (`%method`) |
|---|---|---|---|
| `LOEWDIN BOND ORDERS (THRESH 0.050000)` | Wiberg index in the Löwdin basis | **5.1.2** | `LOEWDIN_BONDORDERTHRESH` |
| `Mayer bond orders larger than 0.100000` | Mayer bond order | **5.1.4** | `MAYER_BONDORDERTHRESH` |

(Both listed in manual 5.1.12, Table 5.3.)

**Why this is recorded rather than adopted.** The radius test is
geometry-derived and therefore **independent of the wavefunction under
examination**, while a bond order comes from that run's own density — weaker
evidence for policing that run's own orbitals, even though bond order reads the
total density and the check reads single orbitals. So it is not a swap to make
silently.

**The reason to record it at all** is the failure mode the radius table already
has: a per-element-pair Cordero table with a hand-set `COVALENT_BOND_TOLERANCE`
of 1.2 is a hand-rolled mechanism. The next time it fails on a heavy-element
pair, the right first move is to compare it against the printed bond orders on
that molecule — not to widen the tolerance again. See also
[relative-vs-absolute-cuts](#relative-vs-absolute-cuts).

# Rule E — space and root sizing

<a id="rule-e-band-test"></a>
## rule-e-band-test

*Supports: rule E's edge test, and why the old "band" test was removed.*

**The band test was removed as anti-correlated with the truth.** It fired on
orbitals at roughly 0.02–0.05 or 1.95–1.98 *just outside* the `norb` window. An
edge orbital at 1.97 is barely correlating, which means the window already
reached the end of the correlated manifold — so the band fired only where
expanding proved harmful.

**The value form is strictly more conservative than the positional form.**
Reading `max(noons)`/`min(noons)` rather than `noons[0]`/`noons[-1]`: identical
whenever ORCA's ordering is monotonic in occupation (verified equivalent across
every ordered case), and over **20 000 randomized spaces** the value form never
fired where the positional form did not, since `max >= noons[0]` and `min <=
noons[-1]`. Where ordering is not monotonic the positional form is simply
wrong: on `[1.60, 1.97, 0.01, 0.30]` it fires on *both* sides even though the
space is saturated at 1.97/0.01.

**The occupied side is unreliable, measured.** Over one sweep the occupied-side
branch returned an inert orbital (≥1.991) **every time it fired**, each costing
an attempt and a manual revert. The virtual side is sound: virtuals run upward
in a continuum, so "there is more above" is a safe inference, and both
virtual-side expansions in that sweep were productive.

The mechanism is that CASSCF cannot distinguish "more correlation below" from
"inert σ beneath", because every inactive orbital is pinned at exactly 2.0 by
construction — the signal the occupied-side test needs is absent from the
output.

Cost of the revert machinery, honestly: a false occupied-side fire now spends
**two** attempts (the expansion and its revert) where before it spent one and
left a padded space behind. What is bought is that the molecule ends at the
space actually believed correct, and the direction is never retried.

**The 0.3 eV root-gap threshold has a sweep behind it.** It was 0.05 eV — the
quasi-degenerate/vibronic scale, chosen by analogy and flagged as unchecked. A
validation sweep found the top root of each state-averaged window scoring
roughly **twice as badly** as every root below it, which is what an under-sized
window predicts, and 0.05 eV was letting nearly all such cases through. Widened
to 0.3 eV, still well under typical valence excitation spacing.

(Per-molecule figures from that sweep are deliberately not reproduced. This file
is consulted while deciding, so a state count quoted for a named molecule would
hand the agent an answer it is supposed to derive.)

**Bare atoms are a known weak spot.** With no point-group symmetry, an isolated
atom's degenerate p/d/f manifolds and Rydberg series appear as separate SA roots
with near-zero gaps — a few thousandths of an eV at the top of every window — so
the check fires on every attempt until the budget is exhausted, each converging
cleanly. Not a misfire: every check is locally correct, but the assumption that
a stopping gap exists above the wanted states does not hold there.

<a id="narrow-calculations-beat-wide"></a>
## narrow-calculations-beat-wide

*Supports: rule E's "a molecule is not the unit of work, and this is the DEFAULT
SHAPE", and the sidecar's how-many-calculations decision.*

**The positive cases of the replication arm are the evidence, and the finding is
structural rather than a matter of tuning.** Where the active space and
state-average were *given* and the published values were reproduced, the shape
of those calculations is consistent: many calculations per molecule, each
averaging few roots, most over a single multiplicity block. The blind arms
produced the inverse shape — approaching one calculation per molecule, each
averaging several times as many roots. Roughly the same number of states in
total, organised inside out.

**Narrower is better inside the successful protocol too, not just between
protocols.** Ranking its own specs, the ones that reproduced averaged fewer
roots than the ones that did not. So this is not only a coverage effect from
splitting; the narrow window is also more accurate, which is the same direction
as the independent narrow-vs-wide comparison recorded under rule E.

**Why the wide shape loses.** Averaging states that do not share orbitals
compromises the orbitals for all of them, and a window wide enough to reach a
high state has diluted every low one to get there. The wide arm also cannot
express a per-state active space at all: one space must serve every state it
covers, so a valence and a diffuse state are forced onto the same orbitals.

**What this does NOT license.** The grouping is not to be copied from another
study's job layout — that would be reproducing a protocol rather than deriving
one, and it is unavailable to a blind arm by construction. The criterion is
chemical and derivable per molecule: states share a calculation when they are
near-degenerate, or when they are built from the same orbitals. A degenerate
manifold is never split.

**Reproduce:** count specs per molecule and roots per spec in the replication
arm's spec index, against `runs/*/state.json` in each blind arm; then within the
replication arm, compare roots per spec between the specs that reproduced and
those that did not.

<a id="coverage-failure-modes"></a>
## coverage-failure-modes

*Supports: rule E's structural root floor, the quartet-block rule, and the
splitting trigger.*

**Coverage, not accuracy, is what limits this project.** Both arms score only a
small fraction of the reference states available to them, and the arm with the
full ladder improves MAE over the no-policy arm while still leaving most
reference states unpaired. The ladder is already buying accuracy. It is not
buying states.

**Attribution of the reference states never produced**, from the scored output
joined to each run's requested `mults`/`nroots`, in rank order:

1. **Too few roots in the block** — the largest group. The state lies above the
   requested window.
2. **Enough roots, but the space could not build it** — spread across ordinary
   singles, Rydberg states, doubles and transition-metal cases.
3. **No block of that multiplicity at all** — the smallest group, and entirely
   one shape (below).

**The gap test would not have fired on the largest group.** Rule E's root
sub-check keys on a small gap at the top of the window; group 1 is states
outside a window whose top gap was unremarkable. Truncation is the rarer
failure; stopping short is the common one.

**The shortfall is concentrated, not uniform** — which is why a blanket increase
is the wrong fix. On average the arm *over*-requested relative to the
reference's own median state count, in every multiplicity. The misses sit in
dense manifolds: azines and open-shell radicals, where the worst cases asked for
well under half the states the manifold holds.

**Every missing-block failure was the same shape:** quartet states on an
open-shell doublet, where only the doublet block was run. The no-policy arm ran
a quartet block on well under half the molecules that have quartet reference
states.

**Splitting.** The no-policy arm split nothing — one calculation per molecule
throughout — against an arm that split most molecules into more than one.

**Standing of the splitting comparison: weak, and it is not the argument.**
Rows on split molecules scored slightly better, but the comparison is
confounded: a molecule is likelier to be split *because* it is hard, so the
direction of the bias is unknown and probably understates the effect. The case
for the splitting trigger rests on the Rydberg share of the misses — large,
across both the too-few-roots and space-cannot-build groups — not on that
difference.

**Two limits on this analysis.**

- The no-policy arm's failures are not defects in the ladder; they are failures
  the ladder needs a **trigger** for. Where the ladder as written would have
  fired, that is said above.
- Of the "space could not build it" group, the doubles are what rule E's rank
  census was added to catch, and the census postdates those runs. That subset
  may already be closed; this data cannot tell.

**Reproduce:** join the scored output to each arm's `runs/*/state.json` on the
molecule, **case-insensitively** — the scorer lowercases while run directories
keep the published capitalisation of element symbols, and a literal join
silently drops a large minority of molecules and skews every count. See
[[scorer-drops-renamed-stems]].

<a id="coarse-key-pairing"></a>
## coarse-key-pairing

*Supports: `SCORING.md`'s refusal of coarse pairing keys, and rule D's
"a residual of several eV is almost never an accuracy problem".*

**Error rises monotonically as the pairing key weakens.** Grouping scored states
by the key that matched them — multiplicity alone, coarse class, character type,
specific term — the mean error falls at every step from the weakest key to the
strongest, in both arms. Multiplicity alone is worst by a wide margin. That
ordering is the finding: a weak key is not a noisier version of a strong one, it
is pairing states that are not counterparts.

**What the multi-eV residuals actually are.** Inspecting every character-matched
residual above 2 eV in both arms:

- they are overwhelmingly **negative** — the computed state lies below the
  reference state it was matched to;
- they are almost all **ordinary valence single excitations**, not Rydberg, not
  transition-metal, not doubles;
- the residual is **large at CASSCF as well as at NEVPT2**, with the same sign
  and similar size.

That last point rules out a correlation problem: if the reference wavefunction
were sound and only the perturbation were failing, CASSCF would be close. Both
being far out means the computed state is a **different state**.

**The mechanism, read off the rows.** Three shapes, in decreasing frequency:

1. **Same character label, different member of the family.** A molecule carries
   several states of one type — several n→π\*, several π→π\* — so the type
   selects a family rather than a state, and pairing inside it falls back to
   energy order. Our lowest member gets matched to whichever member the
   reference listed, which may be several eV higher.
2. **A type mismatch admitted through a coarser fallback key.** Where the type
   did not match, the scorer dropped to a class-level key and paired anyway —
   producing some of the largest residuals in the set.
3. **A reference row whose own character field is absent, "not determined", or
   mixed**, matched against a pure type because there was nothing else to key
   on.

**Two weaker signals, recorded so they are not mistaken for the mechanism.**
Within a character class, higher-energy members do carry more error and a more
negative mean than the lowest — real, but a modest trend, and the extreme
residuals are not confined to the higher members. Class ambiguity on its own
(the class holding more than one reference state) separates only weakly. Neither
is strong enough to be used as a gate by itself; the key strength above is.

**Refusing the weak keys is bookkeeping, not chemistry.** Recording them
`unmatched` moves their error from the accuracy column to the coverage column,
where it belongs, and leaves a residual that measures states actually
identified. The coverage cost is substantial and is the true state of the
pairing. It must never be reported as an accuracy improvement — that is the
fitting-to-answers this project forbids, and the point of the change is honesty
about what was identified, not a smaller number.

**Reproduce:** group `abs(residual_eV)` by `pairing`; then for every
character-matched row above 2 eV, print `residual_eV` beside `residual_casscf_eV`
and compare `benchmark_type` against `arm_type`.

<a id="doubles-dominate-the-error"></a>
## doubles-dominate-the-error

*Supports: rule E's rank census — "where the space could carry one, zero rank-2
roots is an ACTION".*

**A doubly-excited state computed as a single is the largest single source of
error measured in this project.** Cross-arm scoring was joined to the
reference's own single-excitation percentage (`%T1`; the reference treats values
below ~85% as carrying doubly-excited character, and genuine doubles sit far
lower). Sorting scored states by that gives a clean separation: where the
reference state has real double character and we returned a rank-1 single, the
error is almost an order of magnitude larger than for ordinary singles. Nothing
else in the scoring separates that sharply.

**Computing the double is the fix, and the effect is large.** In the arm that
did produce doubles, the same class of reference state fell back into the
ordinary error range. The arm with no engineered policy produced a double for a
double **never**, across every opportunity it had; the arm with the ladder
managed it for most of them. That difference is most of the MAE gap between the
two arms.

**Leverage.** These states are a small minority of everything scored and carry a
large fraction of all absolute error, and they make up much of the extreme tail.
Closing the class is therefore worth more than any across-the-board improvement
to the states that already work.

**The error distribution is not Gaussian, and the mean is the wrong summary on
its own.** The median absolute error is several times smaller than the mean,
because a small minority of extreme residuals carries most of the total error.
Any statement about "the MAE" that does not also say what the tail is doing
describes almost none of the states in it.

**Two predictors that do NOT work, both worth not rebuilding.**

- **Our own rank census, used as an error predictor.** Roots we compute *as*
  rank 2 are not the bad ones — in one arm they scored *better* than singles,
  in the other only mildly worse. The signal is the **absence** of a double
  where one belongs, never the presence of one. That is why the rule keys on an
  empty rank-2 census in a space that structurally admits doubles, and not on a
  rank-2 root being present.
- **The PT2-vs-CASSCF gate, for this class.** It behaves as
  [its own record](#pt2-casscf-reliability-gate) says, but reaches only a small
  fraction of the extreme residuals. It is a real check for a different failure
  mode; it is not this one.

**A hypothesis the data refuted.** Error tracks pairing strength almost
monotonically — the weakest pairing keys carry the worst errors — and most
extreme residuals are *negative*, both of which `SCORING.md` names as the
signature of mis-pairing. That reading was wrong, or at least not the main
effect: the outliers are overwhelmingly low-`%T1` states while the rest are not,
so they are concentrated in states that are genuinely hard rather than wrongly
matched. Weak pairings should still be refused on `SCORING.md`'s own terms; it
is simply not what moves this error.

**Chemistry, not statistics.** The failures concentrate on cyclic conjugated
ketones and thiones, and on transition-metal diatomics — the classes the
reference itself flags for partial-double character. So the class is
recognisable from the chromophore before the run, which is what makes the rule
actionable rather than retrospective.

**Reproduce:** join the scored output to the reference's `%T1` on
`(molecule, state_label)`, case-insensitively on the molecule (see
[coverage-failure-modes](#coverage-failure-modes)), and cross the
double-character cut against the computed excitation rank.

<a id="state-average-weighting"></a>
## state-average-weighting

*Supports: rule E's degenerate-split diagnosis and the `bweight` convention.*

**Corrected 2026-08-24.** This previously read "ORCA weights roots equally
*across* blocks", which is the opposite of what manual 3.13 states: *"the
program by default chooses equal weights for the multiplicity blocks. Roots
within a given block have equal weight."*

The error was invisible on balanced blocks and decisive on unbalanced ones —
under the old reading a 1+2 split would already weight the two components
equally and matching counts would be unnecessary. So a wrong mechanism sat under
a correct conclusion, which is the hardest kind to notice. A 1+2 split is
weighted **0.50 / 0.25 / 0.25**, not a third each.

**Symmetrising root counts closes real splits, but only on a balanced space.**
Where the per-irrep active-space counts are balanced, matching root counts has
closed splits of **a few tenths of an eV down to the meV level**, repeatedly. Where the space itself
is unbalanced, the same change is *guaranteed* to do nothing, and the attempts
spent on it buy only the knowledge that the space was the fault — which
readback 3 would have given for free.

**"Weights cannot affect the realised space" was asserted here once and never
tested.** No run had varied `bweight` on a fixed block structure and re-read
the per-irrep counts — and the untested claim was used to write off published
specs as structurally impossible. The argument ("the active space is frozen
from the guess before averaging") is true of a single run in isolation and
false of the staged construction actually used to build these spaces, where
the *previous* run's averaged density is the next run's guess.

Standing: **open**. The effect has to be measured, not reasoned about, because
the ordering ORCA writes into a `.gbw` is not predictable. Until a weight sweep
against a fixed block structure has been run and the realised per-irrep counts
read back, "not realisable" is a guess rather than a finding.

**A rank mismatch between degenerate components is decisive on its own.** Where
the two components of one nominally degenerate state come back with *different*
CI excitation rank — one a single, the other a double — the fault is the active
space, not the root count: a genuine degenerate pair is one physical excitation
viewed through two symmetry blocks and cannot differ in how many orbitals
changed. Sharper and cheaper than the energy gap it usually accompanies.

<a id="nroots-bound-figures"></a>
## nroots-bound-figures

*Supports: rule E's "get the state-average bound from `literature.csv`, not a
constant".*

Recompute rather than trusting these — the database grows and the numbers go
stale silently:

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

At the time of writing: median ~**6** total roots for systems with no metal
centre (p75 10), ~**25** for a transition metal (p75 45), ~**21** for the
f-block, whose tail runs much further since an open-f-shell entry taking a
complete manifold state-averages over hundreds of roots.

A metal wants several times an organic's roots, and that is physics, not slack.
`code/literature_check.py` recomputes the per-class distribution and the
degenerate-irrep convention and exits non-zero on drift. It is a report, not a
gate: a handful of new rows can move a median without the rule being wrong,
because the rule is about degeneracy, not about a count.

**A wide state-average is not free.** Where the same states are computed under a
narrow and a wide window, the narrow one is closer to reference more often than
not — a modest effect per state, a few hundredths of an eV in the median, but
consistent, and free.

**A narrower window is not a subset of a wider one.** Root ordering reshuffles
with the average rather than truncating, so a state present at N roots can be
absent at N−1.

---

<a id="rank-census-unconditional"></a>
## rank-census-unconditional

*Supports: rule E's rank census running on every converged run, not only where a
double is suspected.*

**The argument is rule G's, transplanted.** Rule G had to make the same
correction for Rydberg states and states why in its own words: *"whether a
molecule has low-lying Rydberg states must come out of the probe, never go into
it, or the rule becomes circular (a lookup on molecules already known to need
them, not a procedure)."* A check that fires only on "a target that is itself a
doubly-excited state" presupposes you already know one is there.

**Nothing in rules A–H can discover an unsuspected double**, checked rule by
rule:

- rule **E**'s edge tests read boundary NOONs, and a missing double does not
  move them;
- rule **E**'s root-count sub-check widens a window that "can keep returning only
  single-excitation roots at any practical root count";
- rule **D** evicts on composition, which a double does not offend;
- rule **H** then signs off on "orbitals sensible, occupations clean,
  literature-consistent" — not one of which can see a state that was never
  computed.

**Unlike rule G, it costs no probe job.** Rydberg needed MCRPA because the
Löwdin table rule D reads is the **reduced** one, which aggregates over
principal quantum number, so a diffuse 3s is indistinguishable from a valence 2s
there. Rank is not hidden: ORCA already prints the configurations with their
weights for every root, governed by `TPrint` (default 1e-3) and `PrintWF` (`0` =
CFGs only, or `csf`/`det` for the full expansion) — manual **3.13.3.5**. The
census reads output every converged run has already written.

**Limits, stated so this does not become a mandate to manufacture doubles.** The
census *reports*; it does not require that every molecule yield a rank-2 state,
and most will not. And it is not licence to widen `nroots` indefinitely hunting
one — the stopping signal at two failed increases still binds. What changed is
only that the *absence* of a double is now measured and written down rather than
never looked for.

# Rule F — literature cross-check

<a id="nevpt2-basis-sensitivity"></a>
## nevpt2-basis-sensitivity

*Supports: rule F's "an NEVPT2 residual is not purely a statement about the
active space".*

**Measured across 542 excitations at four basis sizes** (King, Hermes, Truhlar &
Gagliardi, *JCTC* **2022**, 18, 6065): NEVPT2 "shows quantitatively worse
results as the basis set is decreased **even as the wave function remains
qualitatively well described**", because its perturbers "are less capable of
describing dynamic correlation within a smaller basis set". MC-PDFT on the same
wavefunctions does not degrade that way.

**Consequence for attribution.** Where a comparison crosses basis sets — against
a reference computed in a different one, or after any basis change of our own —
some of the residual belongs to the basis, and attributing all of it to the
active space is wrong.

**Why it usually does not bite here.** This project's arms run aug-cc-pVTZ to
match the reference set, so the basis is a control and a residual can measure
the space. It bites the moment that stops being true.

# Rule G — Rydberg states

<a id="diffuse-manifold-position"></a>
## diffuse-manifold-position

*Supports: rule G's "do not assume the diffuse manifold begins above the
valence virtuals".*

**Both orderings happen, and they separate at no cost.** Where the MCRPA probe
has been run from a *sound valence* solution, the manifold has usually begun
right at `hi+1` — the valence window stopping close to where the diffuse one
starts — but not invariably: it has also been found starting one orbital further
out, with `hi+1` itself confirmed still valence by the same probe. So `hi+1` is
the place to check first, never a boundary to assume; the probe is what locates
it, and a fixed offset is not a substitute.

**The inverted case is a window fault, not a manifold fact.** In an augmented
basis the diffuse manifold frequently begins *at the LUMO*, interleaved among or
entirely below the valence virtuals. A frontier window of the usual size then
fills with diffuse orbitals and contains **no valence virtual at all**, so the
ordinary valence excitation is what cannot form. The symptom is a whole block
arriving far too high, valence and Rydberg alike, on a space that looks
correctly sized.

**The tell is the ground CI weight.** A window full of diffuse orbitals has
nothing to correlate and comes back at CI weight ≈ 1.00 (readback 2), while a
valence window that merely stops short correlates normally and is simply missing
the acceptor.

The two failures come from opposite guess orderings:

- **occupation-ordered** (correlated natural orbitals) push a Rydberg acceptor
  to the very bottom of the virtual list, because it carries almost no
  ground-state occupation — the window holds valence virtuals and no acceptor;
- **energy-ordered** (SCF) in an augmented basis pull the diffuse manifold up to
  the frontier — the window holds acceptors and no valence virtual.

**Why the three rules conspire.** Rule E cannot discover a diffuse orbital: its
virtual-side test looks for appreciable occupation, and a Rydberg orbital sits
at NOON ≈ 0 until a state occupying it enters the average. Rule D evicts one if
it arrives — delocalised, wrong shell character — correctly, for every other
purpose. And orbitals and roots must move together: a diffuse orbital added
while `nroots` covers only valence states stays empty and is rotated back out,
while roots added without the orbital just return higher valence states.

**Verification catches about half.** Expect the "dominant CI configuration
actually occupies an added orbital" gate to catch roughly half of the runs that
converge cleanly under this rule and produce nothing anyway — in each case a
molecule where too few orbitals had been added.

**The diffuseness score: exponent, not index.** Scoring by **smallest Gaussian
exponent** per (atom, angular momentum) separates the two classes by an order of
magnitude — a valence n→π\* state carries well under 0.1 diffuse weight, a
Rydberg state 0.8–1.0. Scoring by basis-function **index** instead looks
equivalent and is not: in an augmented basis the virtual space is largely
*spanned* by diffuse functions, so index-weight over-reports badly, flagging the
LUMO and a large fraction of the whole virtual space. Exponent is the physical
quantity; index is bookkeeping.

Treat the result as a spectrum, not a label. One molecule's lowest state landed
squarely in the ambiguous middle, genuinely intermediate because the state
carries real valence/Rydberg mixing — a threshold will mislabel such states
wherever it is put.

**Scan every state, not the first few.** One molecule's first four states were
inactive→active (valence) with active→virtual weights of 0.011–0.016, and its
Rydberg signature did not appear until state 7 at 0.357. Stopping early returns
"no low-lying acceptor", which was false. The signature also has two shapes —
several donors into one virtual, and one donor spread over several — so keying
on either alone misses half.

**MCRPA's own energies run ~+0.5 eV high** (CASSCF linear response, no dynamic
correlation), so it identifies and never answers. From a singlet reference it
returns **singlets only** — every root came back `1A`.

**MCRPA reports no irreps, and `! UseSym` does not change that.** Checked rather
than assumed: rerunning with `! UseSym` on — with the CASSCF block confirming
symmetry was active by printing `IRREP= A'` — still produced states labelled
`1A`, byte-identical to the symmetry-free run. Two of three test molecules
additionally aborted outright.

**An untested route, recorded so it is not re-derived.** The exponent score
needs `orca_2mkl` and a molden file because the *reduced* Löwdin table
aggregates over principal quantum number. The **unreduced** table does not:
`LOEWDIN ORBITAL POPULATIONS PER MO` (`Print[P_OrbPopMO_L]`, manual 5.1.2.1)
gives one row per contracted shell, and `! LargePrint` already prints it — so
every `guess_sym`/`guess_nat`/`guess_rlx` probe in this repo has been writing it
all along. Which row is the augmenting one is read, not assumed: `BASIS SET IN
INPUT FORMAT` lists the shells in the same order with their exponents (verified
on aug-cc-pVTZ carbon — five S shells, the fifth at 0.04402 is the augmenting
one; four P, the fourth at 0.03569).

**But it is not a drop-in, and must not be quoted as one until calibrated.**
Scored both ways on one symmetry-probe run of a small carbon-containing radical,
the two agree on the coarse occupied/virtual split and disagree materially per
MO — a carbon 1s core orbital came out **33.9%** diffuse from the unreduced
table against **0.000** from the exponent route, and a virtual **91.1%** against
**0.354**. At least one is wrong on those orbitals and which is not established;
a throwaway parser is the likeliest culprit. MCRPA + the exponent score stand as
rule G's method until someone runs the sensitivity check every derived
classifier here owes: a known-Rydberg and a known-valence MO, agreement to an
order of magnitude, before a single verdict is quoted.

<a id="mcrpa-probe-gates"></a>
## mcrpa-probe-gates

*Supports: rule G's three probe gates and the RPA/TDA tag rule.*

Three ways an MCRPA probe misleads, and what each looked like when measured.
All three were hit while running rule G's identification step over a sweep; each
is cheap to gate and none is visible from a single state.

**The amplitude tag differs between RPA and TDA.** Full RPA prints `(+)` for the
excitation half (and `(-)` for de-excitation); TDA drops that half and prints
`( )`. A parser keyed on `(+)` matched nothing on TDA runs whose outputs carried
**5168** and **3991** amplitude lines respectively, and reported a max
active→virtual weight of **0.0000** — indistinguishable from "this molecule has
no Rydberg acceptor". It bit immediately after TDA was adopted as the default
for open-shell probes, so the fix for one problem activated another.

Found by reading a sibling arm's classifier, which had already hit the same trap
and documented it in its module docstring with a known-wrong test case. That is
the "grep before you build" rule failing on its third instance in one session.

**Complex RPA roots on open-shell references.** Measured across completed
probes: **most doublet probes** aborted with `found complex root pair(s). Not
handled yet!` after `Metric became linearly dependent by N vectors`; **no
closed-shell probe** did. Both retried under `TDA true` then ran. One doublet ran cleanly
under plain RPA, so the correlation is strong but not a law — and manual 5.8
states MCRPA is *"primarily for open-shell and strongly correlated systems"*,
which refutes the tempting inference that open-shell references are unsupported.
TDA was adopted as the default because the failure is common, the remedy is
documented, and the cost when unnecessary is nil since rule G takes no energies
from MCRPA.

**Unnormalisable eigenvectors.** A printed contribution is a squared coefficient
and cannot exceed 1. Well-behaved probes peaked at **0.36–0.53**. Pathological
ones reported **58** and **60** under full RPA, and **240** and **577** under
TDA, with the Davidson solver restarting repeatedly. This is invisible per
state: one such run's individually-read state showed weights of 0.25/0.18/0.13
and looked entirely reasonable while the same run carried a weight of 58
elsewhere.

**Spurious null roots.** Of five probes, two opened with exactly two states at
`E = 0.000000` carrying unnormalisable coefficients and three had none — so
discarding by position rather than by energy throws away real states more often
than not.

<a id="angular-momentum-match"></a>
## angular-momentum-match

*Supports: rule G's "diffuse is not enough — the angular momentum has to match
the target".*

**A space can be full of diffuse orbitals and still be unable to build the
target state.** Measured on two `3d` targets of one light hydride, run as
separate specs. Both spaces held active orbitals scoring **0.86–0.90** on the
exponent-based diffuseness scale (calibrated on that molecule set at valence
**0.039** against Rydberg **0.753**, a 19× separation) and so passed the
ordinary "are diffuse orbitals present" check. Decomposing that weight **by
angular momentum** showed all of it was diffuse s and p; neither space held a
diffuse d, and neither `3d` state formed at any root count.

**The required orbitals were not contiguous with the window.** In the same case
the four virtuals immediately above the active window were diffuse but s/p, with
d-fractions of **0.003–0.147**, while the diffuse d orbitals sat several
positions further out at d-fractions up to **0.96**. A fixed increment would
have stopped short of them.

**Totally symmetric acceptors smear; non-totally-symmetric ones do not.** The
`3dz2` target, being totally symmetric, mixes with its irrep's many diffuse s
orbitals: its d character came back split **0.496/0.305** across two roots with
no clean assignment, and the best-matching *energy* belonged to a root whose
acceptor scored **d = 0.000**. The `3dxy,x2−y2` target, in irreps where it was
the only diffuse orbital of its symmetry, came back at **0.986** and reproduced
its reference to 0.08 eV once the space reached it. So a smeared acceptor is a
reason to doubt an identification, not a licence to take the closest energy.

---

<a id="no-selector-finds-rydberg"></a>
## no-selector-finds-rydberg

*Supports: rule G's "no automated active-space selector fixes this".*

**Every automated selector ranks orbitals by static correlation, and a Rydberg
acceptor carries almost none.** It sits at NOON ~ 0 until a state occupying it
enters the average — the same reason rule E's virtual-side test cannot discover
one. So an importance ranking puts the orbital rule G exists to find at the
**bottom** of its list, and used as a check would argue for evicting it.

**The authors of the entropy-based scheme say so themselves.** Stein & Reiher
(*J. Comput. Chem.* **2019**, 40, 2216): "Rydberg states or other highly excited
states **cannot be constructed from active spaces that contain only the valence
orbitals** and extensions will be needed for them". Their recommended
minimal-basis protocol carries the qualification "unless highly excited
(Rydberg) states are of interest".

**Standing:** this is a structural property of importance ranking, not a gap in
any particular implementation — DMRG orbital entropies and the cheap
approximations to them fail it identically. The MCRPA probe is therefore not a
stopgap awaiting a better selector; it asks which orbital a *particular excited
state* needs, which is a different question from which orbitals correlate the
ground state.

# Resources

<a id="ci-dimension"></a>
## ci-dimension

*Supports: "size resources by CI DIMENSION, never by root count".*

Sizing on root count instead cost four job-cycles in one sweep, and the mistake
is easy to make because `nroots` is the number you were just editing.

- A **4-root** job looks cheap and gets a short walltime on that basis, but at
  CAS(14,13) it is **2.9 M determinants** and hits the wall regardless of how
  few states were asked for.
- CAS(9,16) is **7.9 M** and died on "Not enough memory for NEVPT2" at
  `%maxcore` 3000 **and again at 7000** — on 8 cores and 32 GB. Read that as a
  data point about *those* resources, not as a ceiling: a `%maxcore` inherited
  unchanged from a small valence job is the actual fault.
- The dimension moves fast with `norb`: CAS(14,14) → CAS(14,11) is **11.8 M →
  108 k**, and CAS(9,16) → CAS(9,12) is **7.9 M → 392 k**. Three orbitals and
  four orders of magnitude. Worth knowing when a space is genuinely oversized —
  **not** a licence to trim one the chemistry requires.

**A trivial active space is not automatically a cheap job.** `dim` governs the
CI step alone; the SCF and the integral transformation that precede CASSCF scale
with the *whole* molecule and the *whole* basis. A molecule with many atoms in
an augmented, high-zeta basis can spend hours in integral generation before
CASSCF starts, even when the active space is a handful of determinants — so a
job under-resourced on the strength of a small `dim` times out having never
reached the step `dim` was sized for.

---

# Symmetry

<a id="cleanupcoords-corruption"></a>
## cleanupcoords-corruption

*Supports: `! UseSym`'s prohibition on `CleanUpCoords False`.*

**On this ORCA 6.1 install the keyword silently corrupts the SCF by several
hartree.** ORCA reorients the molecule into its canonical symmetry frame and
builds the symmetry-adapted orbitals *there*; the keyword suppresses the
coordinate update, so the SALCs no longer match the coordinates the integrals
use. The projected basis stops being orthonormal, the variational principle
stops binding, and energies come back **below** the true minimum — with clean
convergence banners, plausible excitation energies and correct per-irrep
active-space counts. Only the total-energy gate catches it.

**Scope of the measurement.** The corruption arrives with this keyword alone
and is independent of RI, of MPI parallelism, and of whether the basis is
augmented. `! UseSym` on its own is sound and reproduces the symmetry-free
energy to within numerical noise.

**Standing: measured, not documented.** Manual 2.19.6 does not say the
reorientation is skipped along with the idealisation, so this is behaviour of
the installed build rather than a documented restriction — and it should be
re-checked after an ORCA upgrade rather than assumed to persist.

<a id="irrep-multiplicity-ambiguity"></a>
## irrep-multiplicity-ambiguity

*Supports: `! UseSym`'s "a per-irrep root count doesn't say which multiplicity
owns which root".*

A source stating "one root in irrep X, one in irrep Y" for a calculation
spanning more than one multiplicity is consistent with several different
assignments — both roots could belong to the same multiplicity, or one to each,
and which way round is not fixed by the notation.

This is a real ambiguity, not a formatting detail, because a wrong reading
produces a cleanly converged, entirely plausible calculation with nothing
announcing the mistake: "wrong assignment of a root to a multiplicity" and
"right assignment" both converge, both pass every structural readback, and
disagree only in a number nothing here can check without outside information.

Resolve it once against a state pinned down some other route — an independent
citation, or a state identified by character (irrep, CI configuration,
degeneracy) rather than energy order — before letting either reading become a
convention. Adopting one without that check is a guess carrying a citation's
authority it did not earn.

<a id="somo-boundary"></a>
## somo-boundary

*Supports: the `nel` derivation — "classify occupied by occupation > 0, not
`occ > 1.0`".*

**The difference is exactly a SOMO.** A test written as `occ > 1.0` reads as
"doubly occupied", which is the wrong question for this derivation and silently
drops any orbital at occupancy exactly 1.0 into the virtual list — corrupting
the occupied stack the interleaving reads from *and* the electron count in the
same stroke, for every irrep holding the open shell.

Checked on a hand-built open-shell case: the `occ > 1.0` form returned orbitals
**[1, 2, 3] with `nel` 4**; treating the SOMO as occupied returns **[2, 3, 4]
with `nel` 3**, which is the right answer. One boundary condition, and the whole
derived space shifts by an orbital.

**It is NOT "the n orbitals closest to the HOMO–LUMO midpoint by energy".**
Virtual orbitals cluster tightly just above LUMO while occupied ones spread far
below — hundredths of a hartree up against tenths down — so ranking by
|E − midpoint| systematically over-selects virtuals and will return **zero**
occupied orbitals in an irrep that should contribute a pair. The failure is
one-directional: it always under-counts electrons, so a suspiciously small `nel`
is the symptom.

**Diffuse orbitals must be subtracted before interleaving.** A diffuse orbital
is unoccupied in the ground state, but occupied-first interleaving hands it an
occupied slot anyway, so the count comes out too high by exactly 2 electrons per
diffuse orbital, never too low. The misses concentrate on odd per-irrep counts,
where occupied-first is what puts the extra orbital on the occupied side.

**The failure is not small.** Where a mis-counted window forces a diffuse
acceptor to be doubly occupied, the requested state cannot form at all and the
block returns something else entirely: **errors of several eV that collapse to
zero on a single integer**. A count can match while the orbitals differ, which
is exactly why readback 3 passes and the energy does not.

<a id="open-shell-usesym"></a>
## open-shell-usesym

*Supports: `! UseSym`'s "run the reproducibility check, don't assume it fails".*

Tested directly across a set of open-shell molecules, **every one reproduced its
converged energy** under `LargePrint` vs `NormalPrint`.

**Read the CONVERGED energy, not the first match.** A first pass at that very
check appeared to show every molecule failing by **tens of hartrees**, because
it read the **first** `Total Energy :` line in each output. An SCF prints one
per iteration and different verbosity emits different iteration sets, so the two
runs were being compared at different points of the same convergence path. Using
`FINAL SINGLE POINT ENERGY` (or the last match) turned a total failure into a
total pass — the reversal itself is the tell that the parse, not the chemistry,
was being measured.

<a id="largeprint-loewdin"></a>
## largeprint-loewdin

*Supports: the printing section's `! LargePrint` note.*

**RETRACTED 2026-08-26: `! LargePrint` DOES print the Löwdin populations rule
D's composition check reads.** This record previously claimed the opposite —
that LargePrint gives the orbital listing, the `Irrep` column and the character
table and "then only `LOEWDIN ATOMIC CHARGES`", so the per-MO decomposition
needed a separate switch and "rule D is unusable without it".

The refuting evidence was already on disk when the claim was written. Every
`guess_sym` / `guess_nat` / `guess_rlx` probe (~60 runs) had an input of the
form

    ! RHF aug-cc-pVTZ AutoAux RIJCOSX UseSym LargePrint TightSCF SlowConv

with **no `%Output` block at all**, and every one of those outputs contains
`LOEWDIN REDUCED ORBITAL POPULATIONS PER MO` *and* the unreduced `LOEWDIN
ORBITAL POPULATIONS PER MO` (and the Mulliken counterparts).

This is the "grep what you already have before concluding" failure in its
false-negative form, and the third recorded instance of one root error — a grep
result trusted without checking what it ran against. The cost was low here (a
redundant keyword, and a belief that a labelling probe was impossible without
it) but the belief was load-bearing for rule D.

**`NormalPrint` truncation is worse than "may not cover a large one".** As
little as a third of the MO space may be printed, and the truncation window is
*method-dependent*: UHF and ROHF on the same molecule and basis reported
different per-irrep MO counts — impossible for a quantity symmetry and basis fix
completely, so at most one could have been right, and in fact neither was.

**The CASSCF module prints `LOEWDIN REDUCED ACTIVE MOs` with no flag and under
`NormalPrint`**, so rule D's ordinary composition check needs no probe at all;
the probe is for labelling MOs *outside* the active space.

**Why `noiter` is the right form for a labelling probe.** It re-reads the
converged `.gbw` and runs **zero** iterations, so the probe cannot move the
orbitals it exists to label even in principle. The reproduced ROOT 0 energy is
then the check that the probe *is* that calculation: agreement to eight decimals
says the labels refer to the run being labelled. That check matters because a
probe is exactly the kind of helper job whose own correctness nobody verifies.

---

# Scoring

<a id="degeneracy-identification"></a>
## degeneracy-identification

*Supports: the scoring section's identification routes, strongest first.*

**Degeneracy is the strongest identification available with no symmetry label.**
Where a state is degenerate in the true point group and the calculation runs in
an abelian subgroup, its components must return at the same energy in different
blocks — and the reduction says which blocks (linear-in-C2v: Π = B1+B2, Δ =
A1+A2, Σ non-degenerate).

It cuts both ways, and the second is the valuable one:

- It **confirms** a state no label was available for. An A1 root and an A2 root
  arriving at the same energy is a Δ, settling a term symbol a reference may
  never have supplied.
- It **refuses** a state that would otherwise be banked. A reference that must
  be non-degenerate cannot be matched by a computed *pair*, however close the
  energy — and "however close" has meant agreement to **0.012 eV** on a value
  that was correctly refused, then confirmed as a genuine pair by the two
  components tracking together under a changed state-average. A coincidence does
  not survive that test; a real degeneracy does.

**The totally-symmetric block is the least reliable place to read a degenerate
term's energy**, because every other state of that overall symmetry lives there
too — the ground state, unrelated terms, other manifolds. The
non-totally-symmetric components are exclusive to the term.

A corroborating check costs nothing once the block structure is trusted: a
correct construction tends to reproduce *other*, untargeted degeneracies
elsewhere in the same spectrum.

**The transition-dipole route degrades with the point group.** In C2v only one
irrep is dark, so polarisation labels nearly every state. In D2h, from a totally
symmetric ground state, **all four g irreps and Au are dark — five of eight** —
so those states are mutually indistinguishable and a symmetry-free run cannot
label them at all.

**Borrowed CI configurations have a free test.** Two runs order their active
orbitals independently, so a configuration string means something only inside
one run. The test: **a triplet cannot lie above the singlet of the same orbital
excitation.** If the borrowed mapping implies it does, the mapping is wrong.
Where the implied ordering *is* physical the mapping is usable and has been used
successfully — a condition on the technique, not a ban.

<a id="ci-derived-irrep"></a>
## ci-derived-irrep

*Supports: the scoring section's "irrep from the CI configuration" route.*

In an abelian group the irrep of a configuration is the product of the irreps of
the orbitals that differ from the reference — donor and acceptor for a single
excitation, with each singly occupied active orbital in an open-shell
configuration contributing its own factor — computable from the CI string alone,
with symmetry off.

It earns its keep exactly where several near-degenerate states share one donor
with different acceptors, or one acceptor with different donors: **nearest-energy
pairing can cross-match a whole family against the wrong partners, with every
individual residual still small and each one individually plausible**, while the
derived symmetry catches the whole family at once.

Where several small "errors" on a labelled cluster reorganise into one large,
internally consistent pattern under character-based re-pairing, that
reorganisation is the signature of a wholesale identity swap, not of several
unrelated inaccuracies.

**Script it once rather than re-deriving by hand.** This was the identified
blocker for a whole class of molecules — dense azine manifolds under D2h, where
most irreps are dark and energy-order pairing is unusable. The technique is
sufficient to identify them, but doing it by hand for every root of every attempt
was slow enough that it did not get applied consistently, and states a script
would have identified were left `NOT_COMPUTED` or unmatched instead.

<a id="block-splitting-cost"></a>
## block-splitting-cost

*Supports: the scoring section's note that the cost of separate jobs is not
established.*

**A plausible estimate of it was wrong, and the way it was wrong is the
finding.** A whole-arm comparison showed non-ground-multiplicity states running
high by **several tenths of an eV** where jointly-run arms did not, which looks
exactly like separately relaxed orbitals.

Re-running two molecules with the blocks joined — one variable, nothing else
changed — moved the triplets by roughly nothing on one and a fraction of the gap
on the other, **in the opposite direction to the one predicted**. The apparent
bias was **mis-paired states**, not orbital relaxation: the computed triplets
were already correct to a few hundredths of an eV and were being matched to the
wrong references.

Two lessons worth more than the number would have been. A systematic offset
visible in an aggregate is a *hypothesis about a mechanism*, and the aggregate
cannot distinguish "computed wrong" from "matched wrong" — only re-running the
one variable can. And when scoring is known to be mis-pairing states, every
pattern in the scored output is suspect, including the ones that look physical.

**Do not state a verdict from a partial sample.** An effect read off the runs
that have finished so far will change sign, change size, or evaporate as the
rest land. The reason is structural, not bad luck: runs do not finish in random
order, so the early sample is biased toward whatever converges fastest.

<a id="nevpt2-parsing"></a>
## nevpt2-parsing

*Supports: "parse NEVPT2 energies by the ROOT column, never by position".*

NEVPT2 reorders states relative to CASSCF, so a state listed first under NEVPT2
may be a higher CASSCF root entirely. **Three consecutive attempts at this were
wrong in different ways, and each produced plausible output:**

- reading energies positionally silently swapped states;
- taking only the last `NEVPT2 TRANSITION ENERGIES` block left the other
  multiplicity's states holding CASSCF energies, mixing levels of theory and
  inflating every error by **~3.9 eV** — the size of the dynamic correlation;
- scanning rows to end-of-file let the absorption-spectrum tables overwrite
  entries, putting one state *below* its own ground state.

That last one is the general lesson: **check that the ground state comes out
lowest** before trusting any aggregate. It is one line and it catches nearly
everything.

<a id="scoring-script-bugs"></a>
## scoring-script-bugs

*Supports: "never write a fresh scoring script without a known-pass and a
known-fail case".*

**Measured across a full scoring pass, every false verdict traced to a bug in
throwaway Python written to check a batch of runs, not to a chemistry mistake:**

- a curly-vs-straight-quote mismatch that flagged **26 correct spaces** as
  deviant;
- a "relabel fallback" that inflated exact-match counts from **289 to a false
  436**;
- a substring match that silently attributed one molecule's reference values to
  a different molecule's rows;
- a drift-screen parser that returned zero for every orbital in every run and
  reported a uniformly clean bill of health.

Each cost a round of debugging unrelated to CASSCF, and each would have been
caught immediately by one known-pass and one known-fail case. The rewrite is
where the bug gets reintroduced, which is the argument for extending one scoring
module rather than writing a new one per checkpoint.

---

# Process failures

<a id="probe-before-grep"></a>
## probe-before-grep

*Supports: "never build a measurement before checking whether ORCA already
printed it".*

**Cost here: over a hundred probe jobs, a method that had to be withdrawn, and
two retractions — on a quantity sitting in files already on disk.**

The shape: a large batch of rows was classified "active space unverified"
because those runs had symmetry off and printed no `Irrep … #(active)=`
breakdown. Two probes were invented to recover it, and both were withdrawn — one
because `GuessMode=FMatrix` rebuilds the very space it was meant to measure, the
other because a sensitivity check showed its verdicts swung almost entirely
across a plausible threshold range, with the median case sitting inside the
ambiguous band.

**The real fault was upstream of both.** Hundreds of runs *did* print the exact
breakdown. The scorer selected, per reference state, whichever run had the best
**energy** — which systematically preferred symmetry-*off* fix runs over
symmetry-*on* base runs, discarding the measurable calculation in favour of the
better number. The data were never missing; a selection rule chosen for one
purpose had silently decided a different question. Reading the base runs
directly took one pass and resolved nearly all of them.

Quantities that need no threshold and are already printed: `Irrep … #(active)=`
(any symmetry run), `AVAS P matrix eigen values` (names every selected MO,
separation ~0.99 vs ~0.01), `Determined orbital ranges` (the window itself).

**The tests that survived separate by orders of magnitude** — total Löwdin
weight for diffuseness (~17% vs ~89%), shell identity (99.3% d_x²−y²) — and that
separation is what made them trustworthy, not the fact that they were also
Löwdin populations.

**The empty-grep variant, same root error.** AVAS syntax was declared "not in
the greppable manual" and several specs were blocked on a fabricated
"documentation gap" promoted as the highest-leverage next action — while the
syntax sat in `manual/orca/text/` at section 3.13.7 the whole time, with a worked
example. Every grep had been issued from a subdirectory containing no `manual/`
tree at all.

That was the third instance of one root error in a single sweep, two producing
false positives and one a false negative. **The direction is not the tell; the
tell is that the grep's *target* was never verified before its *result* was
believed.**

<a id="collapsed-guess-scf"></a>
## collapsed-guess-scf

*Supports: "never seed from a `.gbw` without checking the total energy of the
run that produced it".*

**A guess `.gbw` inherits none of the care taken downstream, and a collapsed SCF
announces itself only in the total energy.** Measured: one symmetry-guess SCF
reported a total energy of **+13.05 Eh** for a molecule whose HF energy is about
**−114 Eh**, while printing `SCF CONVERGED AFTER` and `ORCA TERMINATED
NORMALLY`. Its MO listing had no core orbitals at all — the lowest was at −0.26
Eh where a fluorine 1s belongs near −26 — and was not energy-ordered: an empty
orbital at −0.72 Eh sat above a doubly-occupied one at −0.03 Eh.

The CASSCF seeded from it aborted at CI initialisation with `NORB==0`, because
the realised window put zero orbitals in two of the three requested irreps. That
reads as an active-space problem and is not one.

Scanning every guess probe in that sweep found **nearly all** plausibly
negative, **1 positive**, and **3 that had *aborted* yet still left a `.gbw` on
disk** which `%moinp` read without complaint. Four attempts had been seeded from
an unusable guess; three failed outright and one completed **9.3 Eh above its
siblings**.

Renaming the bad files rather than deleting them turns a silent corruption into
a loud `MOREAD` abort at zero macro-iterations.

<a id="sanity-check-that-cannot-fail"></a>
## sanity-check-that-cannot-fail

*Supports: "never accept a calculation on a sanity check that cannot fail".*

A probe was validated on orbital *counts* — the MO count matching the basis
dimension, the electron count matching the molecule — and **passed**, while its
total energy was **positive** for an ordinary bound molecule. The SCF had
collapsed and the counts could not see it, because counts are fixed by the basis
and the formula, not by the solution.

The same structural point appears in scoring as "check the ground state comes
out lowest": one line, against something already known, catching whole classes
of silent failure that no internal-consistency check can reach.

**Isolate variables in probe runs too.** Changing the SCF type and adding a
convergence keyword together cost three rounds of not knowing which one had
caused what, on a helper calculation whose only job was to label orbitals.

<a id="missing-moinp"></a>
## missing-moinp

*Supports: "never resolve a missing input file by searching for its name".*

A `MOREAD` pointing at an absent `.gbw` aborts in GUESS at zero
macro-iterations — easy to fix and easy to fix wrongly. A wildcard search for
the filename returned one belonging to a **different molecule**, and nothing in
the name says which system the orbitals describe. That happened here and was
caught only because the link source was printed.

The check that should have been there from the start: verify the geometry file
is byte-identical to the one in the run directory before submitting.

<a id="cannot-be-expressed"></a>
## cannot-be-expressed

*Supports: "when you conclude a thing cannot be expressed, treat that as a
hypothesis".*

A limitation inferred from the options you happen to know about is a statement
about your reading, not about the program. It has already happened here: a
target that could not be specified along a single axis was declared unreachable
and **a set of molecules excluded on that basis** — while the manual documented
both a per-block count that removes the need to choose, and repeated blocks that
remove the shared frame entirely.

The related measured aborts, both with documented remedies:

- **Redundant auxiliary basis** (`SHARK is not equipped to deal with this`,
  raised during the RI/J metric decomposition, before CASSCF starts).
  Substituting a different auxiliary set does **not** fix it — the redundancy is
  a property of the geometry and the diffuse functions on it, not of which
  auxiliary set was chosen. One job spent refuting that is worth it before
  reaching for a third substitution.
- **NEVPT2 integral-transformation abort** (`ReIndex failed to read I_AV`)
  following a clean, below-HF CASSCF. Not a resource limit — the transformation
  reports done. Where it has been separated cleanly it tracked the *shape of the
  state-average*: calculations with a single block, or with two blocks identical
  in multiplicity and root count, completed; those whose blocks differed in
  either aborted. The CASSCF numbers are already in hand when this fires.

<a id="fitting-to-answers"></a>
## fitting-to-answers

*Supports: the two stopping rules under `! UseSym`.*

**Do not infer a missing parameter by fitting it to reference energies.**
Scanning candidate `nel` values and keeping whichever best reproduced a
published energy looks like it works — the error drops sharply — and is
overfitting, because the scan has more candidates per molecule than the molecule
has reference values to constrain them with. The tell is that the winners are
not chemically defensible: spaces holding fewer electrons than the chromophore
does will win on a molecule with one or two reference numbers.

**When every structural check has passed and a residual still stands, that is
the stopping point.** Space realised as intended, ground below HF, healthy CI
weight on the expected configuration, correct excitation rank, identity
confirmed by character — where all hold and a computed value still disagrees
with an independent reference, nothing in the output identifies a defect left to
correct. Inventing a further change there is fitting to the expected answer one
variable at a time instead of all at once, and doing it incrementally does not
make it more defensible.

This applies with particular force to a pair of calculations sharing every
control available and differing only in which state each targets: where one
reproduces an independent reference and its sibling does not, the residual is
not reachable by any lever the ladder provides, because the levers are exhausted
by construction the moment the shared controls are confirmed sound.

<a id="pt2-casscf-reliability-gate"></a>
## pt2-casscf-reliability-gate

*Supports: rule H's third precondition, the `|dE(NEVPT2) − dE(CASSCF)| >= 1.1
eV` gate, and the note that two other reference-free estimators are null.*

**The claim.** Where a state's excitation energy at CASSCF and at NEVPT2
disagree by more than the gate, that state's result is unreliable. The test uses
only this project's own numbers — no reference value — so it is available on
every finished run, including in an arm blind to the benchmark.

**Origin.** Step 3 of the ABC2 scheme (Bao & Truhlar, *JCTC* **2019**, 15,
5308), where it gates whether an automatically selected active space is trusted,
and quantified independently by King & Gagliardi (*JCTC* **2021**, 17, 2817,
§3.11) over a large set of SA-CASSCF/NEVPT2 calculations.

**Measured here before adoption.** Flagged states carried materially more error
than unflagged ones in both arms, in the same direction, though the separation
was significant in only one — so the gate is adopted on the combination of an
independent published result and a consistent in-house direction, not on
in-house significance alone.

**Sensitivity.** Scanning the cut across a wide range keeps the separation in
the same direction at every value in both arms, so the effect is not an artefact
of where the gate sits. A derived classifier owes this check before its verdicts
are quoted; this one passes it.

**Control — it is not re-finding something already checked.** The flagged rows
contain **no** weakest-key pairings in either arm, so the gate is orthogonal to
pairing strength. They spread across state classes and across many molecules
rather than concentrating in one corner. None of the four readbacks sees this:
they check the total energy, the ground CI weight, the realised space and index
locality, and a state can pass all four while its two levels of theory disagree
by volts.

**Two other reference-free estimators from the same published comparison are
NULL** — no significant correlation with excitation-energy error:

- `E_CASSCF − E_CASCI`, the energy gained by orbital relaxation;
- `N_iter`, the number of macro-iterations the optimiser took.

Both are intuitive and neither works, which is why they are written down: the
cost of rediscovering it is a scoring pass. (This concerns *accuracy* only. The
macro-count remains a sound basis for scheduling judgements about whether a job
is stalled or doomed.)

A third estimator in that comparison is one this project already runs — the
minimum singular value of the overlap between requested and realised active
spaces, i.e. rule D's AVAS space-survival SVD. Real but weak: it separates in
the right direction but far less sharply than the PT2 gate, so it is calibration
for a check already in place, not a substitute for one.

**Reproduce:** for each scored row with a real pairing, compute
`abs(arm_sc_nevpt2_eV − arm_sa_casscf_eV)` and group `abs(residual_eV)` by
whether it reaches the cut.

<a id="relative-vs-absolute-cuts"></a>
## relative-vs-absolute-cuts

*Supports: "prefer a cut RELATIVE to the same calculation over an absolute
one".*

**Where a quantity's scale varies by system, a fixed number is a transferable
threshold only by luck.** Stein & Reiher's automated active-space selection
turns on exactly this: rather than an absolute entropy cut they scale each
orbital's entropy to **the largest one in that same calculation** and take 10%
of it — "a transferable threshold can be identified by scaling the individual
single-orbital entropies to the largest single-orbital entropy of a given
calculation", which "proved to be a reliable and rather universal definition"
and is the *only* parameter in their algorithm (*J. Comput. Chem.* **2019**, 40,
2216).

**`CLAUDE.md` reached that instinct once and then did not generalise it.**
Readback 2 is stated relatively — "judge against that molecule's own healthy
runs rather than an absolute threshold; the signal is the outlier, not the
number" — and every other threshold in the file is an absolute:

| constant | value | rule |
|---|---|---|
| `EDGE_OCCUPIED_MIN` / `EDGE_VIRTUAL_MAX` | 1.95 / 0.05 | E |
| `INERT_AFTER_EXPANSION_NOON` | 1.99 | E |
| `NROOTS_EDGE_GAP_EV` | 0.3 | E |
| `MIN_EXPECTED_ELEMENT_WEIGHT_PCT` | 50 | D |
| `SPACE_SHELL_DOMINANCE_PCT` / `MIN_ORBITAL_SHELL_WEIGHT_PCT` | 70 / 30 | D |
| `ACTIVE_CORE_WEIGHT_PCT` | 20 | D |
| `COVALENT_BOND_TOLERANCE` | 1.2 | D |

Those are not wrong — several are deliberately permissive and were calibrated
here (see [shell-floor](#shell-floor), [leave-one-out](#leave-one-out),
[rule-e-band-test](#rule-e-band-test)). The finding is about what to do when one
of them **next misfires**: re-expressing it relative to the same run's own
distribution comes before widening it. Widening an absolute cut is what this
file already warns against for the covalent radius table — see
[bond-order-vs-radius-table](#bond-order-vs-radius-table).
