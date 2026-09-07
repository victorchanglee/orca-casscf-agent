# `! SlowConv` silently overrides the CASSCF orbital-improvement step

**Measured 2026-09-03 on this ORCA 6.1 install, across 362 runs already on disk in this arm.**
Undocumented: the manual describes `SlowConv` as an **SCF** keyword and describes the CASSCF converger
default separately, and nothing in either place says the first changes the second.

## PRIOR ART — most of this was ALREADY KNOWN IN THIS ARM, and I re-found it. Correction added 2026-09-03, same day.

**I wrote the sections below as a new finding. They are not, and the record has to say so**, because
this arm's own rule is to grep before building and I did not grep the verdicts before writing this file.
`tools/converger_check.py` — written after this note — found three flagged runs, and reading them showed
the knowledge was already on disk:

- **`runs/ScO/verdict.md`**: *"The manual calls **SuperCI_PT** the CASSCF default; **this build runs
  SuperCI with a DIIS switch**. So setting `orbstep SuperCI_PT` explicitly is a real change, not a
  no-op — established earlier this session when the echo changed to `SuperCI(PT)` only once it was set
  by hand."*
- **`runs/nitrosomethane_1__s01/verdict.md`**: *"This build's default is **SuperCI with a DIIS
  switch** — established earlier in this arm by reading the `Algorithm …` echo rather than trusting the
  manual's stated default."*
- **The session's own memory index already carried it**, in
  `orca-switchstep-diis-default` — including the corollary I had just violated:
  *"dropping `orbstep TRAH` alone does NOT implement rule C; it hands the finish to DIIS"*, measured
  on `pyrazine` attempt 04. So this was not merely on disk, it was loaded at session start. **The
  failure was retrieval, not knowledge**, which is why the guard added here is a tool
  (`tools/converger_check.py`) and a read of ORCA's own `ORBITAL-IMPROVEMENT-STEP:` echo, rather than
  an intention to remember.
- **`runs/ScS/verdict.md`** already had the *second* half too: *"`switchstep` is **not a field of the
  `State` dataclass** (`state.py` has `orbstep` but not `switchstep`), so the key I set was **silently
  dropped** — the invented-key failure mode."*

So the override, and the ignored `switchstep` key, were both discovered on earlier molecules by reading
the echo, exactly as they should have been.

**What is actually new here, and it is narrower but does matter:**

1. **The scope, measured.** The earlier records established the behaviour one molecule at a time. Nobody
   had asked how far it reached. It reaches **257 of 257** ordinary attempts, with **105 of 105**
   probe/helper runs on the other side of the split.
2. **The attribution, corrected.** The earlier verdicts call it *"this build's default"*. **It is not the
   build's default.** The same binary, on the same day, gives `SuperCI(PT)/SuperCI(PT)` whenever
   `! SlowConv` is absent. The cause is a keyword this arm sends by template default, not a property of
   the installation — which is a materially different fact, because it means (a) the alternative fix is
   to stop sending `SlowConv`, and (b) **probe and helper jobs have been running a different converger
   from attempt jobs all along**, since they omit it.
3. **The `orbstep`-alone half-fix**, now demonstrated on two real runs rather than reasoned about.
4. `tools/converger_check.py`, so this is not re-derived by hand a fourth time.

**The method error is worth more than the finding.** I read a settings block, was surprised, measured
it across 362 runs, and wrote it up — without once grepping `runs/*/verdict.md` for the thing I was
about to announce. The arm has recorded this shape before in the opposite direction (*"an 'only X'
claim is exactly what a narrow screen manufactures and cannot support"*); this is the same error
pointed at novelty instead of scope. **A finding is not new because it is new to you.**

## The claim

`! SlowConv` on the simple-input line replaces ORCA's documented CASSCF default
`orbstep SuperCI_PT` / `switchstep SuperCI_PT` with **`orbstep SuperCI` / `switchstep DIIS`** — i.e.
with exactly the pair manual 3.13 warns about.

## The evidence — every run in `runs/`, `probe/` and `mcrpa/` that echoes the settings block

Classified by what the **input** says, read from what the **output** reports
(`ORBITAL-IMPROVEMENT-STEP: Algorithm ...` and `Switch step to ...`):

| input | n | Algorithm | Switch step to |
| --- | --- | --- | --- |
| no `orbstep`, **`SlowConv` present** | **257** | `SuperCI` | **`DIIS`** |
| no `orbstep`, **no `SlowConv`** | **105** | `SuperCI(PT)` | `SuperCI(PT)` |

**Zero counterexamples in either direction.** The 105 no-`SlowConv` runs are mostly probes and helper
jobs, which is why this went unnoticed: the ordinary attempt path always carries `SlowConv`.

**`orbstep` alone does not undo it — `switchstep` must be set too**, which is the second half of the
finding and the part that would have made a partial fix look like a full one:

| input | Algorithm | Switch step to |
| --- | --- | --- |
| `SlowConv` + `orbstep SuperCI_PT` (`nitrosomethane_1__s01` a02) | `SuperCI(PT)` | **`DIIS`** |
| `SlowConv` + `orbstep SuperCI_PT` + `switchstep SuperCI_PT` (`formaldehyde_1__s01` a02) | `SuperCI(PT)` | `SuperCI(PT)` |

The switch is not hypothetical — ORCA announces it mid-run:

    ===>>> Convergence to 3.0e-02 achieved - switching to Step=DIIS

## Why it matters, in the manual's own words

- Manual **3.13**, the documented defaults: `orbstep SuperCI_PT # default`,
  `switchstep SuperCI_PT # default after ||g|| < 'SwitchConv'`.
- Manual **3.13**: SuperCI_PT *"is robust with respect to orbitals that are exactly doubly occupied or
  empty"*, and — explicitly — ***"SuperCI, DIIS and KDIIS can struggle with active orbitals, that have
  an occupation of exactly 2.0 or 0.0!"***
- Manual **2.6** defines `SlowConv` only as *"Selects appropriate SCF solver parameters for difficult
  cases"*. It says nothing about CASSCF.

**A rule-G Rydberg space is defined by orbitals at NOON ≈ 0.** So on precisely the specs this arm has
found hardest, `SlowConv` has been selecting the converger pair the manual warns against, while
CLAUDE.md's rule C reasons throughout as though SuperCI_PT were running.

`templates/orca_casscf.inp.j2` renders `SlowConv` as the **default** value of
`extra_convergence_keywords`, so every ordinary attempt in this arm has been affected.

## What this does NOT claim

**It does not say the arm's converged results are wrong.** 141 specs converged under SuperCI/DIIS and
their four readbacks are unaffected — a converger determines *how you get to* a stationary point, not
whether the point you reached is sound, and readbacks 1–4 test the point. Nothing is withdrawn and no
banked row is in question.

**It does not say `SlowConv` should be dropped.** It does real work on the SCF, which is what it is
there for, and removing it would change more than the converger.

**It does not say DIIS always fails here.** This arm has measured the opposite — near-zero NOONs do not
predict a DIIS stall, and 28 of 31 rule-G specs ran fine on it. What the finding changes is that those
28 were running DIIS *by accident* rather than by the default the policy names, so "the default handled
it" was never the right description of what happened.

## What to do

When rule C's remedy is *"restart under the default SuperCI_PT"*, **say so in the input** — set
**both** `orbstep SuperCI_PT` and `switchstep SuperCI_PT` — because with `SlowConv` on the `!` line the
run will otherwise silently do something else. Both have dedicated `state.json` fields
(`orbstep`, `switchstep`), so neither needs `extra_casscf_lines` and the double-render fault that bit
`diazete__s01` a06 cannot recur.

**How this was found**, because the route generalises: `diazete__s01` a07 was submitted as rule C's
SuperCI_PT restart, descended to `||g||` 1.60e-03, then jumped to 3.23e-02 with the energy rising. The
first thing checked was not the chemistry but **what converger the output says it ran** — and it said
`SuperCI` switching to `DIIS`. Reading the settings block ORCA echoes, rather than assuming the input
implied it, is the whole of it. Readback 3's principle, applied to a keyword instead of an orbital:
**what was asked for and what ORCA built are different objects.**
