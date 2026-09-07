# The zero-weight construction, and which specs it can and cannot repair

## What it is

Where a published `state_average` gives a block **one root** and that block's
lowest root is a different state, compute an extra root and give the unwanted
one weight **zero**:

    nroots ...,2,...
    weights[i] = 0,1

The averaged density then covers exactly the published set of states, at equal
weight. The extra root is machinery for *reaching* the target, not an addition
to the average — ORCA's `ROOT=k WEIGHT=` echo shows it at `0.000000`.

## What it repaired

| spec | block | published roots | construction | SA-CASSCF | SC-NEVPT2 |
| --- | --- | --- | --- | --- | --- |
| `n2+__s05` | Au, Δu below Σu⁻ | 1 | `weights[1] = 0,1` | **+0.0000** | **+0.0000** |
| `ch__s01` | A2, Δ below Σ⁻ | 1 | `weights[2] = 0,1` | +0.548 | **+0.014** |
| `ch__s02` | A1, Δ below Σ⁺ | 1 | `weights[0] = 0,1` | **+0.005** | **−0.042** |
| `con__s06` | A1+A2 quartet, Δ pair | 1 each | `weights[2]`/`[5] = 0,1` | in flight | in flight |

All four had closed `not_reproduced` on the argument that *"a reweighting changes
which orbitals the average optimises, not which of two same-irrep states lies
lower"*. The premise is right; the inference is not. Nothing is inverted — the
lower root stays lower and stays computed, it simply carries no weight.

On `n2+__s05` the effect is measurable in both directions: the **unweighted**
two-root version (three states averaged) returned 9.334 / 9.090, 25 and 8 meV
high; re-weighting to the published two-state average returned 9.309 / 9.082,
exact on both.

## Where it does NOT apply — audited, and the answer is "nowhere else here"

It reproduces the control **only where the published block holds one root**.
Where the published block already holds the roots that were run, zeroing one is
a deviation, not a match.

Every other QUESTDB spec whose verdict invokes the "target is not the lowest
root of its irrep" argument was checked against its published tuple:

| spec | published SA | roots run | candidate? |
| --- | --- | --- | --- |
| `acrolein__s03` | 1,3 | 1,3 | no |
| `beh__s06` | 2,0,0,1 | 2,1 | no |
| `bh2__s04` | 1,0,2,0 | 1,2 | no |
| `c2h__s03` | 2,0,0,1 | 2,1 | no |
| `c3__s02` | 2,0,0,0,0,0,0,0 | 2 | no |
| `cn__s03` | 2,0,0,1 | 2,1 | no |
| `con__s02` | 0,3,3,0 | 3,3 | no |
| `acetone__s04` | 2,0,0,0 | 1,1 | no |
| `allyl__s03` | 0,0,1,1 | 1,1 | no |
| `c2h__s06` | 1,0,0,1 | 1,1,1 | no |

## A separate observation about the weights runs these specs did make

Six of them ran a `weights[]` array at some attempt, and **not one used a true
zero**: `0.02,0.02,0.96` (acrolein__s03), `0.2,0.8` (beh__s06, bh2__s04),
`0.05,0.95` (c2h__s03, c3__s02, cn__s03), `0.1,0.1,0.8` (con__s02). A residual
weight on the unwanted root is neither the published equal-weight average nor a
clean state-specific calculation, so those attempts could not have produced a
scoreable reproduction whatever they returned. Worth knowing before anyone reads
"the weights lever was run" in one of those verdicts as meaning the construction
above was tested. It was not.

---

## CORRECTION (same day): the applicability test above was too coarse

The table in "Where it does NOT apply" compares each spec's published
state-average **total** against the roots it ran, and concludes that a spec which
already ran the published total is not a candidate. **That is the wrong test.**

What matters is whether the **target's own block** holds one published root with
the target as its *second* root. Adding a root to that block at weight zero
leaves the number of *weighted* states unchanged — so the published total is
still matched — while moving the weight onto the state the reference averaged
over.

`cn__s03` is the case that exposed it. Published SA `(2,0,0,1)`: two A1 roots and
**one** A2 root; the run used `nroots 2,1`, so the totals agree and the coarse
test said "no". But its single A2 root returns 9.439 / 8.760, which is
`cn__s02`'s published `2Sigma-` (9.439 / 8.759, already scored reproduced at
9.4385 / 8.7590) — a different spec's state. This spec's `2Delta` is the
**second** A2 root, so `nroots 2,2` with `weights[1] = 0,1` averages over three
weighted states — the published `(2,0,0,1)` — with the Sigma⁻ computed and
carrying nothing.

**Re-audit the other nine rows in the table above on the corrected criterion**
before treating any of them as closed on this ground: for each, find the block
the target belongs to, and ask whether that block's published root count is one
while its lowest root is demonstrably some other state.

The near-miss is worth keeping too: pairing `cn__s03`'s A2 root against its own
reference gives +0.060 / −0.115, residuals that would pass unremarked in a table.
Reading the *sibling's* row is what caught it, not the size of the residual.
