# Scoring a finished sweep against the benchmark

This file is a **support file to `CLAUDE.md`**, not a summary of one. It is NOT
loaded into context every session; `CLAUDE.md` is.

**It is read at the END of a sweep, by whoever has the reference in hand — never
by an arm that is still deciding.** Everything here presumes access to the
answer key. A blind arm must not read it: identifying and classifying a computed
state from its own output is a different job, it reveals nothing, and it lives
in `CLAUDE.md` under "Identifying a computed state from its own output". If you
are mid-run and want to know *what state you computed*, that is the section you
want. This one is about matching a named state to a reference and reporting the
result.

Evidence pointers of the form `[evidence: EVIDENCE.md#anchor]` resolve in
`EVIDENCE.md`, in the same directory.

---

How states are paired with references dominates the reported error — the same
runs score several times worse under naive pairing than under character-aware
pairing, with nothing about the chemistry different. **Decide the pairing rule
before looking at any number.**

## Pairing a computed state to a reference

**Match by character, never by energy order.** Sorting both sides and pairing
them off asserts you computed the same states in the same order. Where a whole
class is missing (Rydberg, say), every pairing past the gap shifts onto the
wrong partner and reports a *coverage* failure as an *accuracy* failure.
Partition both sides into valence/double/Rydberg first, and pair only within a
class and multiplicity.

**"Valence" is too coarse** — n→π\* and π→π\* are both valence and not the same
state; sub-partition by the donor/acceptor character the reference names in its
own term symbol. Where a reference specifies a state by **irrep**, the irrep is
the discriminator and nothing else will do — and an irrep with a multiplicity is
still not enough on its own, so require whatever the reference names beyond
symmetry, `(n,π\*)`, `(π,3s)`, `(n²,π\*²)`, to agree too.

**Classify the computed side before pairing.** Excitation rank comes from the
dominant CI configuration (`CLAUDE.md`, "Identifying a computed state from its
own output"). Pairing a computed single against a doubly-excited reference is
the same error as pairing across classes, and it is invisible unless the
computed side is classified at all.

### A coarse key is not an identification

**A COARSE KEY IS NOT AN IDENTIFICATION, AND THE FALLBACK LADDER IS WHERE THE
MULTI-eV RESIDUALS COME FROM.** Measured across both arms, error rises
monotonically as the pairing key weakens — states paired on multiplicity alone
are worst by a wide margin, then the coarse-class fallback, then character type,
with the most specific key best. That ordering is not a coincidence to be noted;
it says the weak keys are pairing states that are not counterparts.

- **A key of multiplicity alone must never be emitted.** This file already says
  an irrep and multiplicity do not identify a state; multiplicity by itself is
  strictly less. Record `unmatched`.
- **Nor may a character type, where the molecule has more than one state of that
  type and multiplicity.** A molecule routinely carries several n→π\* or several
  π→π\* states; the type then selects a *family*, and pairing inside it falls
  back to energy order, which matches our lowest to whichever member the
  reference happened to list. Require a finer discriminator — the irrep from the
  CI configuration, or the specific donor and acceptor orbitals — or record
  `unmatched`.
- **A reference row whose own character field is absent, "not determined", or
  mixed cannot be character-matched at all.** There is nothing to match on, and
  substituting a coarser key manufactures a pairing rather than finding one.

**Doing this moves error out of the accuracy column and into coverage, which is
where it belongs — it is NOT an MAE improvement and must never be reported as
one.** The chemistry is identical either way. What changes is that the residual
afterwards measures states actually identified, and the states given up are
counted honestly as not identified rather than scored against the wrong partner.
Expect the coverage cost to be substantial; that is the true state of the
pairing, not a regression.
[evidence: EVIDENCE.md#coarse-key-pairing]

**Separating the two causes of a multi-eV residual, at scoring time.** Compare
the residual at CASSCF and at NEVPT2 for the same state:

- **Both large, same sign, similar size** — the wavefunction is describing a
  *different state*. This is the common case for multi-eV residuals, and it is a
  pairing or coverage problem; no correlation treatment will close it.
- **Small at CASSCF, large at NEVPT2** — a PT2 breakdown on an otherwise sound
  reference (intruder state). Rule H's PT2 gate is the reference-free form of
  this, and the fix is rule E's, aimed at the flagged state.

Reading a large residual as "the space needs work" without this check sends
active-space effort at what is actually a mis-identification.

**A reference with no like-character computed counterpart is
NOT_COMPUTED** — never matched to something else to shrink an error term.
**The converse matters just as much: a COMPUTED state with no reference
counterpart must be DROPPED, not paired.** A reference set is often a
curated subset, so a correct calculation routinely produces states it
doesn't list; energy-order pairing inside a class then assigns your lowest
computed state to the reference's lowest listed one. Signature: a large
**negative** error, whole eV not tenths, concentrated in the class with
fewest reference states — no active-space change will move it. **A
repeated state label carrying a footnote marker is one state, not two** —
score the primary value, record the alternative as a footnote, never a
missing state. **Report per-molecule coverage alongside the error** —
computing only a class's first few states and pairing against its lowest
references assumes those are the lowest-energy ones, which partial coverage
doesn't guarantee. Where several small "errors" on a labelled cluster
reorganise into one large, internally consistent pattern under
character-based re-pairing, that's the signature of a wholesale identity
swap, not several unrelated inaccuracies.

## Reading the numbers

**Exclude physically impossible values from the aggregate, but do not let
that end the molecule.** A computed relative state energy above
`config.MAX_PLAUSIBLE_EXCITATION_EV` (30 eV), at either CASSCF or NEVPT2
level, is a corrupted result — an intruder-state PT2 breakdown or worse —
not a real excitation energy. One such value left in a set can dominate its
aggregate error by itself, so drop it from the scoring with the reason
recorded. This is a **scoring** rule: it says the number is unusable, not
that the molecule is finished. The attempt budget is unaffected, and the
next attempt tries a different fix as usual.

**The energies must already have been read correctly**, which is a job for the
run, not for scoring: parse NEVPT2 by the ROOT column, check the ground state
comes out lowest, and reference every block to the ground multiplicity. All
three are in `CLAUDE.md`, "Identifying a computed state from its own output". If
they were not done there, nothing below is meaningful.

**Prefer narrower state-averaged windows** (quantified under rule E).
Splitting multiplicities into separate blocks is cheap; separate *jobs*
also work, at the cost that each relaxes its own orbitals so `dE` becomes a
difference between two orbital sets — note it when it happens. How large
that cost is isn't established — a whole-arm comparison suggesting several
tenths of an eV turned out to be **mis-paired states**, not orbital relaxation.
Two lessons: a systematic aggregate offset is a *hypothesis about a mechanism*,
since the aggregate cannot distinguish "computed wrong" from "matched wrong";
and once scoring is known to mis-pair, every pattern in the output is suspect,
including the ones that look physical.
[evidence: EVIDENCE.md#block-splitting-cost]

**Report the tail, not just the mean — the distribution is not Gaussian.**
Measured across both arms, the median absolute error is several times smaller
than the mean, because a small minority of states in the extreme tail carry most
of the total absolute error. A quoted MAE that does not say what the tail is
doing describes almost none of the states in it. Report median and MAE together, the
count above 1 eV, and what that class *is* — in this project it is
overwhelmingly doubly-excited reference states computed as singles (rule E's
rank census owns the fix). **Never improve the number by removing the tail**:
that is the fitting-to-answers this file forbids, and the tail is where the
chemistry that still needs work lives.
[evidence: EVIDENCE.md#doubles-dominate-the-error]

**Do not state a verdict from a partial sample.** An effect read off
finished runs will change sign, size, or evaporate as the rest land — runs
don't finish in random order, so an early sample is biased toward whatever
converges fastest. Fix the stopping point in advance; report partial
results as partial.
