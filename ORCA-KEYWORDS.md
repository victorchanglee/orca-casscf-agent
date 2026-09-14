# ORCA manual — keywords beyond the template

This file is a **support file to `CLAUDE.md`**, not a summary of one. It is NOT
loaded into context every session; `CLAUDE.md` is.

**Read it before using any ORCA option the template has no field for, and
before building any mechanism of your own.** The escalation ladder in
`CLAUDE.md` governs *when* to act and one-change-at-a-time still applies; this
file only widens *which* change is available within a category, and states what
that costs.

The three `state.json` injection points the ladder writes to
(`extra_convergence_keywords`, `extra_casscf_lines`, `extra_input_blocks`) are
stated in `CLAUDE.md` as well, since the ladder renders through them.

Evidence pointers of the form `[evidence: EVIDENCE.md#anchor]` resolve in
`EVIDENCE.md`, in the same directory.

---

`manual/orca/text/` holds the relevant ORCA 6.1 chapters as greppable plain
UTF-8 — the model chemistries (CASSCF/RAS-ORMAS, ICE-CI, DMRG, NEVPT2,
CASPT2, CASDFT, MRCI) and the essential elements every input needs (input
format, coordinates, basics, parallel, SCF, basis sets, RI, numerical
integration, relativistic, symmetry, initial guess), plus 5.1 population
analysis, 5.2 NBO and 5.8 MCRPA. Each file marks
headings with
`<<<SECTION n.n.n>>>` and fences input examples between `<<<INPUT>>>` and
`<<<END INPUT>>>`, so a hit can be cited by section and the examples found
directly. Add a chapter in `CHAPTERS` and re-run
`code/orca_manual_fetch.py`. See `manual/orca/README.md` for provenance and
for the legacy PDF copies.

**NBO and NPA are documented but NOT AVAILABLE on this cluster — do not
propose them.** Chapter 5.2 and section 5.1.5 both need Weinhold's stand-alone
`gennbo`, located through `NBOEXE`; ORCA "will skip the NPA analysis" when it is
absent (manual 5.1.5). Checked here: `NBOEXE` unset, no `gennbo` on `PATH`, no
NBO module or install under `/apps`. So `! NBO` and `! NPA` are inert, and a run
requesting one silently produces no NPA rather than failing — worth recording
because the NAO table labels every orbital `Cor( 1s)`/`Val( 2p)`/`Ryd( 3p)` and
would be exactly rule G's valence-vs-Rydberg discriminator if it existed here.

You are not limited to the keywords already in the template. When the
escalation ladder's fix for a category isn't working, or a molecule needs
an option the template has no field for (level shifts, `trafostep`,
alternative CI solvers, frozen-core changes, ...), you may use any option —
under two rules:

- **Verify syntax in the manual first, never guess.** Grep
  `manual/orca/text/` for the keyword, read the surrounding page, and only
  use spellings/blocks/values the manual actually shows. If it's not in
  these chapters, don't invent it — that's a `needs_review`, not a guess.
- **Cite it.** The verdict.md reasoning for any manual-sourced option
  names the source by section, e.g. `shiftup 2.0 (manual 3.13.3.1)`.

**Before building any mechanism, search the manual for it. ORCA has probably
already built it.** A rule, not advice: when the next step is something to be
*constructed* rather than configured — orbital bookkeeping, a selection
procedure, a geometry manipulation, a way to hold something fixed — grep
`manual/orca/text/` first, and only start building once that search comes back
empty. The rule above stops a guessed spelling; this one stops the far more
expensive mistake of writing machinery for a problem ORCA already solves, and a
hand-rolled mechanism is usually *worse* because it lacks the constraints the
built-in one enforces.

```
grep -rn -iE "<what you want to do>" manual/orca/text/     # e.g. "active space", "guess"
grep -rn -A4 "<<<SECTION 3.13" manual/orca/text/           # section headings of a chapter
```

Search by **intent** ("select active orbitals", "initial guess", "constrain",
"freeze") rather than by the keyword you expect to exist — the useful hit is
usually a feature name you had not thought of. And read the **option list** of a
block you are already using.

**Two aborts with documented remedies, recorded so the next occurrence costs a
grep rather than a round of substitutions.**

- **Redundant auxiliary basis.** `WARNING! Potentially linear dependencies in
  the auxiliary basis` / `SHARK is not equipped to deal with this`, raised during
  the RI/J metric decomposition and therefore *before* CASSCF starts. Substituting
  a different auxiliary set does **not** fix it: the redundancy is a property of
  the geometry and the diffuse functions sitting on it, not of which auxiliary
  set was chosen, and one job spent refuting that is worth it before reaching for
  a third substitution. Manual **2.7.10.2** gives the actual remedy, a pivoted
  Cholesky trim of the nullspace shells:

      %basis
        PCDTrimAuxJ  Coulomb
        PCDTrimAuxC  Coulomb
        PCDThresh    -1
      end

  `-1` is the documented automatic threshold — do not hand-pick one. This trims
  the **auxiliary** basis only, so the orbital basis, which is a control, is
  untouched and results stay comparable with the rest of the set. That is the
  reason to prefer it over shrinking the basis, which would fix the abort and
  make the molecule incomparable. Verify on one calculation before applying it to
  the rest, and confirm it engaged (`PCD(Thresh=Auto)-ok`) rather than assuming.

- **NEVPT2 integral-transformation abort** (`ReIndex failed to read I_AV`)
  following a clean, below-HF CASSCF. Not a resource limit — the transformation
  itself reports done. Where it has been separated cleanly it tracked the *shape
  of the state-average*: calculations with a single block, or with two blocks
  identical in multiplicity and root count, completed; those whose blocks
  differed in either aborted. `TrafoStep RI` (manual 3.16) is the only documented
  option that changes which transformation runs. Note the CASSCF numbers are
  already in hand when this fires — it is the PT2 step that failed — so the run
  is not necessarily a loss.

**On an error, search the manual before diagnosing.** An ORCA error message is
a search string — grep it in `manual/orca/text/` before reasoning about what it
might mean. The message is often exact about a restriction that is documented in
full nearby, and the surrounding page usually says what to do instead. Guessing
at a cause and testing the guess costs a job cycle each time; the grep costs
nothing.

**And when you conclude a thing "cannot be expressed", treat that as a
hypothesis, not a finding.** A limitation inferred from the options you happen
to know about is a statement about your reading, not about the program — and
it has already cost a set of molecules excluded on a restriction the manual
did not impose. Before recording something as impossible, re-read the full
option list of the block involved.
[evidence: EVIDENCE.md#cannot-be-expressed]

**A documented incompatibility is cheaper than an experiment, but only if the
manual states it.** Where the manual is silent on whether two features combine,
that is genuinely unknown — test it on one molecule rather than assume, and
record the result here.

Recorded results (ORCA 6.1 as installed; re-check after an upgrade):

- **Several AVAS `system` blocks, each with `shell`/`l`/`m_l` targets and its
  own `norb`/`nel`, mis-build the space.** The manual shows multi-system AVAS
  only with `type pz` targets. With per-system counts on shell-targeted systems
  the build printed an `AVAS orbitals` total far larger than the sum requested
  (and, on another molecule, a different wrong total), then either iterated on
  that space or died at the NEVPT2 memory pre-check. Read `AVAS electrons` /
  `AVAS orbitals` before anything else. What works: ONE system naming every
  target AO, with an explicit `norb`/`nel` for the whole space (manual 3.13.7's
  single-system form) — it takes the top occupied and top virtual singular
  vectors of the combined projection.
- **An AVAS-seeded CASSCF runs no SCF.** The guess is the model potential, AVAS
  acts on it, and CASSCF starts (`HFTyp CASSCF`, zero SCF iterations), so the
  output holds no HF energy for readback 1 — run a separate same-species
  HF/ROHF job.
- **This build's AVAS defaults differ from the manual's example printout:**
  threshold 0.45 and minimal basis ANO-RCC (the example shows 0.4 / MINAO).
  Quote what the output prints.
- **AVAS `m_l` for a p shell: `0` = z, `+1` = x, `-1` = y** (Cartesian axes of
  the input frame; manual 3.13.7 gives no mapping). Measured 2026-09-10 with
  three `! NoIter ReducedPop` single-target probes on a planar C2v carbonyl
  (C=O along z, plane yz): the selected occupied orbital came out 72% O pz
  (`m_l 0`), 69% O px + 28% C px (`m_l +1`, the out-of-plane pi) and 89% O py
  (`m_l -1`, the in-plane lone pair). A single occupied target with no virtual
  partner warns `NO VIRTUAL ORBITAL selected` and still runs under `NoIter`.
  Still read the realised component back from `LOEWDIN REDUCED ACTIVE MOs`.
- **This build's CASSCF switch step is DIIS, not the SuperCI_PT the manual
  documents.** Manual 3.13.3.1's option block reads `switchstep SuperCI_PT #
  default after ||g|| < 'SwitchConv'`, but with no `switchstep` in the input
  every CASSCF output here prints `Switch step to ... DIIS` (at ||g|| < 3.0e-2 or
  macro 50) and then logs `Orbital Update [ DIIS]`. So a "default SuperCI_PT"
  run is SuperCI_PT only until the switch, and `MaxRot`/`DThresh` (both
  SuperCI_PT-specific, 3.13.3.1) stop governing the steps after it. Observed
  2026-09-10 on every run read; the DIIS phase has produced whole-active-block
  swaps (`Active Space composition changed by more than 50%`) and flat plateaus,
  in spaces holding active occupations at 2.0 / 0.0 (which 3.13.3.1 says DIIS
  "can struggle" with). `switchstep SuperCI_PT` in `%casscf` requests the
  documented behaviour; read the printed `Switch step to` line to confirm it
  engaged.

Three injection points, all in `state.json`:

- `extra_convergence_keywords` — simple-input keywords appended to the `!`
  line (not just convergence ones, despite the name).
- `extra_casscf_lines` — list of lines rendered verbatim inside the
  `%casscf` block, e.g. `["shiftup 2.0", "trafostep RI"]`.
- `extra_input_blocks` — list of whole `%block ... end` strings rendered
  verbatim before `%casscf`, e.g. `["%method\n   FrozenCore FC_NONE\nend"]`.

All three persist across attempts (unlike one-shot `rotate_pairs`) — clear
them in `state.json` when no longer wanted. The ladder still governs *when*
to act and one-change-at-a-time still applies; the manual only widens
*which* change is available within a category.
