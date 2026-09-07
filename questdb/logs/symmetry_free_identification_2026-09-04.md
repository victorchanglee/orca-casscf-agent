# Identifying a dark state in a symmetry-free run — what works and what is blocked

The S51 route (drop `! UseSym` because the published space has no
totally-symmetric orbital) buys a sound energy and costs the state **labels**.
Recovering them is easy for a bright target and hard for a dark one. This note
records which specs are reachable and which are not, and why.

## The tooling route is BLOCKED for symmetry-free runs

`qtools/ci_irrep.py` recovers a state's irrep from its CI configuration and
needs orbital labels from `code/sym_probe.py`. Both probe modes fail:

| probe mode | result |
| --- | --- |
| `--submit` (with `! UseSym`) | `ci_irrep` refuses: **RE-DERIVED** — `GuessMode=FMatrix` rebuilds orbitals from their energies, so the labels describe orbitals the run never had |
| `--no-usesym [--populations]` | `sym_probe --parse`: **no parseable probe output** — a symmetry-free probe prints no irrep column |

Confirmed on **`cyclopentadiene__s00`** and **`naphthalene__s00`**, both modes
each. The refusal is data-driven, not keyword-driven: `cyclopropenone__s03` was
*accepted* from a `! UseSym` probe, because there the rebuild happened to
reproduce the run's orbitals closely enough. Both behaviours are correct.

The tension is structural: S51 needs symmetry **off**, irrep labels need it
**on**, and `! UseSym` re-derives rather than reads. There is no `CMatrix`
escape — ORCA silently overrides `GuessMode CMatrix` under `! UseSym`.

**What would unblock it**: a `sym_probe` mode that assigns irreps from the
Löwdin coefficient pattern of a symmetry-free `.gbw`. The raw data is already
there — the `--no-usesym --populations` probe writes
`LOEWDIN REDUCED ORBITAL POPULATIONS PER MO`; only the parser expects an irrep
column that a symmetry-free run does not print.

## But the character table sometimes settles it with no labels at all

**Read what state symmetries the active space can produce before assuming the
dipole is useless.** Where every orbital in the space belongs to one of two
irreps, the reachable state irreps are just their pairwise products.

- **`octatetraene__s00`** — C2h, labels `ag,au,bu,bg`, published space
  `(0,4,0,4)`: four au and four bg, **no ag and no bu**. Products:
  `au⊗au = Ag`, `bg⊗bg = Ag`, `au⊗bg = Bu`. So the space produces **only Ag and
  Bu** states; Bu is *u* and therefore bright, Ag is dark. **A dark root is an
  Ag state, necessarily.** No probe, no parser, no threshold. (The reference
  agrees: that spec's `f_osc` is blank.)
- **`naphthalene__s00`** — D2h has **five** dark irreps (Ag, B1g, B2g, B3g, Au)
  and its π space spans four of them, so products land in several dark irreps at
  once. Eight of fifteen excited roots came back dark. Not separable this way.

So the discriminator is not "is the target dark" but **how many dark irreps the
active space can actually reach**. Count that first; it is free.
