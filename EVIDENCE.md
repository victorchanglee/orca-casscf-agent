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

# Readbacks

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
per-element rule still correctly refuses two carbons para across a benzene ring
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
closed splits of **0.1–0.2 eV to a few meV**, repeatedly. Where the space itself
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
probes: **4 of 5 doublets** aborted with `found complex root pair(s). Not
handled yet!` after `Metric became linearly dependent by N vectors`; **0 of 5
singlets** did. Both retried under `TDA true` then ran. One doublet ran cleanly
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

Scanning every guess probe in that sweep found **271 of 279** plausibly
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
