# Starting a new molecule — the sidecar

This file is a **support file to `CLAUDE.md`**, not a summary of one. It is NOT
loaded into context every session; `CLAUDE.md` is.

**Read it in full before writing any `molecules/<mol_id>.json`.** It is used
once per molecule, at attempt 0 — which is why it lives outside `CLAUDE.md` —
and nothing in it is optional. From attempt 1 onward the run is carried by
`state.json` and the escalation ladder in `CLAUDE.md`, and this file is not
consulted again.

Rules referenced here (A–H, the four readbacks, "Things to never do") are in
`CLAUDE.md`. Evidence pointers of the form `[evidence: EVIDENCE.md#anchor]`
resolve in `EVIDENCE.md`, in the same directory.

---

A geometry alone is not enough to start. `molecules/<mol_id>.xyz` needs a
`molecules/<mol_id>.json` sidecar giving at minimum `nel`, `norb`, `mults`
and `nroots`; `molecule_setup` refuses to run without it rather than invent
an active space. Everything else falls back to a default (`charge` 0,
`basis`, `rel_method`, `nprocs`, `maxcore_mb`, `max_attempts`, `partition`,
`walltime`, `do_nevpt2` on, `do_soc`/`do_ssc` off).

**Check the geometry file's own charge, and the target multiplicity's
parity, before the first submission** — both free, both catching a failure
unrelated to the active space. A geometry file's header/comment often
states the charge explicitly; defaulting to the sidecar's `charge 0` without
reading it computes a different species. Independently, multiplicity is a
hard constraint on electron-count parity (odd-electron ↔ even-multiplicity
is impossible either way) — an inconsistency between assumed charge and
stated multiplicity is settled by arithmetic before any orbital is built. An
initialization or CI-dimension error on the very first attempt, with
nothing about convergence or guess quality, is this — not a ladder problem.

**You write that sidecar, from `database/literature.csv`.** Start with:
```
python -m casscf_agent propose --mol-id <mol_id> [--d-count dN] [--ligands <ligand>,<ligand>]
```
which prints candidate entries — `active_space_nel`/`norb`,
`active_space_orbital_description`, `active_space_protocol`,
multiplicities, method, citation — and deliberately stops there: reading a
number off the nearest row isn't the same as judging it analogous. It
searches two ways: **a transition/f-block metal in the geometry** → by
`metal_center` → `d_electron_count` → `ligand_set`; **anything else** (most
of the workload) → `compound_name`/`formula` by name (an organic has none
of the metal keys) — add `--name TERM` (repeatable) for names the `mol_id`
doesn't match, including a **parent chromophore** — naming the unsubstituted
parent finds rows for a substituted one. A name match is **not** analogy, and the
tool says so — just a way to find candidate rows.

That judgement is yours, bound by:

- Analogous means the same **chemistry**, not the same atoms. Metal complex:
  **same metal, same oxidation state, same coordination environment**.
  Main-group/organic (no such schema key): the criterion is the
  **chromophore** — same functional group and conjugation (carbonyl n→π\*,
  conjugated π, amide). A parent carbonyl grounds a substituted one because
  both are carbonyls, not because both contain carbon; a cyclic isomer does not
  ground its open-chain counterpart merely because the names match. An
  exact-structure entry
  (`structure_file` match) outranks any analogue.
- Prefer what `active_space_protocol` reasons about over a bare orbital
  count — the good entries record *which* orbitals and *why*, including
  smaller spaces tried and failed.
- **Cite the `entry_id`s you relied on** in the sidecar's `grounded_in`
  list (a real field, not prose) and in the first `runs/<mol_id>/verdict.md`
  entry — an uncited space is indistinguishable from a guess.
  `grounded_in` is also what makes rule F's cross-check work for anything
  without a metal: `find_comparable()` selects by `metal_center` →
  `d_electron_count` → `ligand_set`, and an organic has none of those, so
  the query matches everything and discriminates nothing — the cited rows
  become the comparison set instead, taking precedence over the metal query
  even when a metal IS present (a generic same-metal match is mostly
  noise). Keep the prose too: `grounded_in` records *which* rows, notes
  record *why* they're analogous.
- **Set `expected_active_elements`** — **required**, same standing as
  `nel`/`norb`/`mults`/`nroots`; `init_state()` refuses without it. A list
  of atomic symbols naming the atoms the active-space orbitals are claimed
  to be built from — every sizing decision already states this in prose,
  the field just makes it checkable (what rule D's composition check
  compares each converged orbital against). Empty is refused at read time —
  silently disabling the check is indistinguishable from inventing a space.
- **When the cited row says WHICH orbitals, build them with AVAS rather
  than trusting the frontier.** `active_space_orbital_description` is filled on
  most rows, typically already in AVAS's own terms; taking only `nel`/`norb` and
  letting ORCA fill from the frontier discards that description and is not the
  same space. See rule D for syntax and for the three things AVAS changes —
  it **realises** a space rather than grounding one (naming the orbitals is
  still your judgement: `grounding_type: chemical_intuition`, empty
  `grounded_in`, and an AVAS-derived count is never written down as though a
  source stated it); it **overwrites** `nel`/`norb`, so a cited `(n,o)` becomes
  a **check**, to be resolved at attempt 0 rather than six attempts later; and
  it **cannot reach diffuse orbitals**, so a cited space with Rydberg
  components is rule G's problem.
- If nothing is genuinely analogous, that's a `needs_review` — not a guess,
  not the nearest row used anyway. Add a properly cited row to
  `literature.csv` instead.
- **Chemical-intuition fallback:** when `propose()` finds
  nothing analogous and no independent citation gets added to
  `literature.csv`, size the active space from general quantum-chemistry
  knowledge (chromophore/electron-counting reasoning, standard textbook
  treatment for the bonding pattern) rather than defaulting to
  `needs_review`. Not the same as citing a row, never dressed up as one:
  `grounded_in` stays `[]`; set `"grounding_type": "chemical_intuition"`
  (omit the key entirely — never `"literature"` — for normal cited spaces,
  so its absence is itself the signal for the common case); the sidecar's
  `notes`/first `verdict.md` entry spells out the actual chemical reasoning
  at the same rigor a citation summary would get, minus the citation; rule
  F's cross-check is skipped (nothing to check against) — say so explicitly
  rather than letting it silently pass; the flag must propagate to any
  results export so a reader can tell citation-grounded from
  judgment-grounded results.

  **State the intuition as target ORBITALS and let AVAS derive the count — do
  not pick `nel`/`norb` directly.** Both are ungrounded, but not equally
  auditable: "CAS(8,7) looked right" is a bare number, while "the π system spans
  these six atoms, so the target AOs are their perpendicular p orbitals" is a
  chemical claim that *produces* one, and can be checked three ways a bare count
  cannot. So for a molecule with no analogue, the honest starting space is the
  smallest one carrying chemistry you can actually name — usually the valence π
  system, or a bond's σ/σ\* pair for a dissociation. Record the target AO list,
  derived `(n,o)` and `tol` in the sidecar notes. Still
  `grounding_type: chemical_intuition` — deriving rigorously doesn't make it
  cited — but intuition another chemist can audit.
  [evidence: EVIDENCE.md#chemical-intuition-sizing]
- **How many calculations, before how big.** The sidecar describes *one*
  calculation, so the first sizing decision is how many there should be. Expect
  more than one for most molecules: group states into a calculation only when
  they are near-degenerate or built from the same orbitals, and give the rest
  their own. A single wide state-average covering everything a molecule needs is
  the shape that has measured worst — see rule E, "A molecule is not the unit of
  work". [evidence: EVIDENCE.md#narrow-calculations-beat-wide]
- **Multiplicity blocks.** An **open-shell doublet ground state has a low-lying
  quartet manifold**, and running `mults 2` alone was the single most systematic
  omission measured across an arm — every missing-block failure in it was a
  quartet on a doublet radical. Decide the blocks from the configuration, not
  from what a reference happens to list.
  [evidence: EVIDENCE.md#coverage-failure-modes]
- **Sizing `nroots`**: read `nroots_per_mult` *and* `low_lying_states_eV`
  for `grounded_in` rows — state count matters as much as space size, and
  `propose()` prints both — then pad 1-2 roots per multiplicity beyond what
  the entry used. State-averaging that truncates mid-way through a
  near-degenerate group biases every state in it, not just the ones left
  out, so margin here beats the extra CI cost. Rule E checks this directly
  once converged and will expand `nroots` further if the window's top is
  still crowded — catching it at sizing time saves that attempt.

  **Where the space implies a dense manifold, ask for it now.** Rule E expands
  by one root per attempt, and the measured shortfall on the molecules that
  fail is several roots — a gap the attempt budget cannot walk. With `o` active orbitals below
  the frontier and `v` above, the low manifold holds on the order of `o*v`
  single excitations per multiplicity; where that is large (azines, open-shell
  radicals), size to it at attempt 0 rather than discovering it six attempts
  later. Where it is small, do not pad — a wide state-average dilutes.
  [evidence: EVIDENCE.md#coverage-failure-modes]

The sidecar is read **once**, at attempt 0; from then on `state.json`
carries the run and the ladder mutates it. So the sidecar stays a record of
what was originally chosen, and is worth keeping accurate.
