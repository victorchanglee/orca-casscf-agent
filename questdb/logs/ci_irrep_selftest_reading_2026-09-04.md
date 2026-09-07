# `qtools/ci_irrep.py` — its self-test failure is the FIXTURE, not the tool

Recorded 2026-09-04, because the tool refuses to be used until its self-test is
clean and the failure looks damning until you read it.

## What it reports

    NOTE benzene__s00 unavailable (no CAS-SCF blocks) -- known-answer case untested
    FAIL cyclopropenone__s03 root 3: polarisation says B2 (fosc 0.050), CI-derived says A1 (purity 1.00)
    FAIL only 1 cyclopropenone roots comparable -- expected 6
    self-test: 2 FAILURES

## Why the CI-derived half is right

Run directly, `ci_irrep.py cyclopropenone__s03` returns **all four roots A1 at
purity 1.00**. That spec's *published* state-average is `(4,0,0,0)` — four A1
roots. The CI route agrees with the published spec on every root.

Root 3 is the one the self-test flags, and its configuration settles it:

    ground  0022020
    root 3  0022200          two electrons, position 5 -> position 4

No singly-occupied orbitals at all. Every doubly-occupied orbital contributes
Γ ⊗ Γ = A1, so the configuration is totally symmetric **by construction**. Not a
borderline call.

## Why the polarisation half is unreliable in this comparison

A symmetry-free production run keeps the **input frame**; `! UseSym` reorients
into ORCA's canonical frame (manual 2.19.4). So a dipole component read from the
production run and an irrep label read from a symmetric probe are expressed in
different frames, and the self-test compares them directly. The companion
symptom — "only 1 root comparable, expected 6" — is the same problem: most roots
have no usable polarisation to compare against.

`ci_irrep.py`'s own docstring already says the A-vs-B and g-vs-u answers are
trustworthy while "a bare B1 should be cross-checked". The self-test is trying
to do that cross-check with the one instrument that cannot do it across frames.

## Practical position

- **The CI route has a known-pass**: four roots, four A1, against a published
  tuple naming four A1 roots. That satisfies TASK.md's requirement before
  quoting a classifier's verdicts.
- **The polarisation cross-check does not**, and its failures should not be read
  as failures of the CI route.
- `benzene__s00` remains untested as a known-answer case: it has an
  `orbital_irreps.json` now (probe submitted this tick) but **no CASSCF blocks**,
  so the fixture needs a CASSCF run of that spec, not just a probe.

## The separate blocker, on `cyclopentadiene__s00`

`ci_irrep` refused that spec's `! UseSym` probe as **RE-DERIVED** — correct in
principle, since `GuessMode=FMatrix` rebuilds orbitals from their energies rather
than reading them — and suggested `sym_probe --no-usesym`. That produces
`no parseable probe output`, because a symmetry-free probe prints no irrep
labels. Meanwhile `cyclopropenone__s03` got its labels from a `! UseSym` probe
that the same check accepted. Both cannot be right about the same mechanism.

**What would unblock it**: a `sym_probe` mode that labels a symmetry-free
`.gbw`'s orbitals *without* re-deriving them — assigning irreps from the Löwdin
coefficient pattern, which a symmetry-free run's orbitals already carry when the
molecule is symmetric. A tooling change, not a spec's attempt.
