# What is in `logs/`, and which file answers what

Orientation only. **No scoring happens in this arm** — `results.csv` carries this arm's own
SC-NEVPT2 values and nothing else, and TASK.md puts the reference key out of bounds. Comparison is
done elsewhere, by something that has both sides.

## The deliverables

| file | what it is |
| --- | --- |
| **`results.csv`** | **the deliverable.** One row per banked state: `mol_id, state_label, ci_character, method, computed_eV, grounding_type, grounded_in, outcome`. No reference or residual columns, by design. |
| `decisions.csv` | append-only index of every decision, one row per attempt. The **narrative** record is each spec's own `runs/<mol_id>/verdict.md`; this is the index, not the record. **Seven keys resolve to no `runs/` directory** — six are the sweep's first molecules (`acetaldehyde`, `acetone`, `acrolein`, `allyl`, `BeF`, `BeH`), logged before the `__sNN` convention and since reorganised under `__s00`/`__s01` with their verdicts intact; `__process` is a deliberate non-molecule entry. Verified in `banked_row_verification.md`. |
| `results.csv.bak-2026-08-31-preverify` | snapshot before the five corrections in `banked_row_verification.md`. Kept so those edits are reversible. |
| `results.csv.bak-2026-08-31-pregrounding` | snapshot before the 13 `grounding_type` corrections on `thiopropynal` and `ScS` (see below). |
| `results.csv.bak-2026-09-01-prerank` | snapshot before the 15 excitation-rank corrections in `rank_census_audit.md`. |
| `health_history.json` | per-job iteration samples used by `tools/health.py` to compute a *recent* rate. Machine state, not a record. |
| `benchmark_traceable_entry_ids.txt` | `literature.csv` rows whose DOI traces to the reference benchmark, so they can be refused as grounding. See `runs/cyanogen_1/verdict.md` for a worked refusal. |

## The analysis notes, and what each is for

- **`early_closure_audit.md`** — the `needs_review` class, and the most consequential audit in this
  directory. **Six of eight specs had stopped with 2-5 attempts unspent**, all on a variant of "no
  further lever", several citing each other's failures. **All six were re-examined; each got a
  different lever, and the levers disagreed with each other** — which is the evidence this was a
  per-molecule audit rather than one procedure applied six times. `ZnO__s01` came back from
  `needs_review` at 6/8 to **converged at 8/8 with 16 states banked**. The recurring cause was never
  chemical: each closure had named something unreachable **without grepping for it** — `weights[i]` is
  manual 3.13, TRAH on a probe reference is manual 5.8, rule G's roots half is in rule G, and one
  spec's untried guess ordering was already sitting on disk in `mp2nat/`. Two results cut the other
  way and matter as much: `weights[i]` was **refused** on `ZnO__s01` (no root occupied a diffuse
  orbital, so nothing to up-weight) and **refuted** on `nitroxyl__s01` (occupations rose 47%/49%, count
  unmoved). That audit left one question recorded rather than acted on — **and it has now been settled
  against the arm's own convention, on 2026-09-02** (full reasoning in `runs/nitroxyl__s01/verdict.md`):

  **The `≥5 RETAINED diffuse orbitals` bar was this arm's invention, not rule G's, and it has been
  withdrawn.** Rule G states `≥5` exactly once, for orbitals **added**, and says why — *"the acceptor
  isn't known individually in advance … the whole neighbourhood is what's reliable."* Its acceptance
  test is stated separately and is **per state**: the dominant configuration occupies an *added*
  orbital **and** that orbital is verified diffuse in this run. No retained count appears anywhere in
  it. The arm had been running both criteria at once without noticing: `ZnO__s01` a07/a08 banked
  **16 rows on four** retained diffuse orbitals under the per-state gate, while `nitroxyl__s01`
  refused **nine states on four**. Same count, opposite disposition, decided by which sentence went
  into which conditions block.

  Decided on the policy text with neither outcome in view, because the correction is **not symmetric**
  and runs in the flattering direction: the per-state gate retracts nothing already banked, whereas
  adopting `≥5 retained` arm-wide would have destroyed ZnO's sixteen rows. `nitroxyl__s01` was the
  only spec **still standing on** the retained count when the correction was made; it reopened and closed
  **converged at 6/8 with nine states banked** (three of them genuine doubles) off a re-read of
  attempt 04 — no new job. **A claim in its own earlier closure was wrong and is corrected there**:
  `pyridazine__s01` was *not* refused by this bar, it passed at exactly five; what was refused there
  was four *states* whose acceptor was not an **added** orbital. A lone convention had been recorded
  as a corroborated one.

  The transferable point is about instruments, not Rydberg states: **a bar that no available lever can
  move is an exclusion criterion, not an acceptance criterion.** Three levers were aimed at this count
  and all three were refuted on their own measurements — window composition (`nitroxyl__s01` a04,
  identical stationary point), coverage (`ScF__s01` a03, 1 of 5), demand (`nitroxyl__s01` a05,
  occupations +47%/+49%, count unmoved).

  **Scope of the bar, corrected the same day after a proper screen** (the first pass understated it).
  It was **near-standard practice**, not a one-off: a narrow pattern finds **31** specs stating a
  `≥ N orbitals diffuse > 0.5` PRIMARY condition and a deliberately over-inclusive net returns **49**
  candidates — the narrow one demonstrably missed `isobutene__s01` and `imidazole__s01`. It recorded an
  explicit **FAIL in three** specs: `ScF__s01` (a02 zero, a03 one), `NCO__s01` (a04, 1 of 14) and
  `nitroxyl__s01`; the first two had already been reopened on other grounds. **No banked row anywhere
  was refused by it** — checked, not assumed: `oxalyl_fluoride__s01`'s withholdings are per-state
  character calls and `NCO__s01` banked its MO11 states. And `NCO__s01`'s live attempt-06 condition
  already read *"the count … is recorded either way"*, i.e. the corrected treatment, reached
  independently on that molecule's own evidence before this was written down centrally.

  **The method error is the same shape as the bar it corrects**, and is recorded because it will recur:
  the "only spec" claim came from grepping for phrasings already in mind. An "only X" claim is exactly
  what a narrow screen manufactures and cannot support — screen wider than the target and classify by
  reading.
- **`rank_census_audit.md`** — the *excitation rank* on every banked row, re-derived mechanically from
  each row's own run. **15 rows across 8 specs were corrected**; one (`hexatriene` S3) had asserted a
  rank the output cannot support, and one (`beryllium__s01`) had the rank deciding the state's identity.
  Also records the rule-H prerequisite check: at the time of that audit all **137 of 137** converged specs had an MCRPA probe
  that terminated normally, verified by artefact rather than by grepping prose.

  **Re-run 2026-09-02 over the current 140 converged specs, and made two-part**: probe artefact
  terminated normally **and** a rank census actually *stated*. **140 of 140 pass both.**

  **The second half needed a correction mid-audit, which is the part worth keeping.** Requiring a fixed
  `ground=/single=/double=` shape flagged **26 of 140** as censusless. Reading the flagged specs showed
  all four sampled had a perfectly good census written in ordinary English — *"one rank-2 double"*
  (`butadiene__s01`), *"three rank-2 roots"* (`tetrazine__s01`), *"rank-2 roots at 13.482, 14.607,
  15.553"* (`ethylene__s01`), *"the census flags root 10 as a DOUBLE"* (`OH__s01`). An **18%
  false-positive rate**, entirely in the classifier. Widened to the shapes the arm actually writes, the
  count goes to zero. The probe half never had this problem because it tests an **artefact**
  (`ORCA TERMINATED NORMALLY` in a real `.out`), not prose — which is the standing reason to prefer
  artefact checks, and the standing reason to **read the hits before reporting a number** when only
  prose is available.
- **`banked_row_verification.md`** — the integrity record for `results.csv`. Every banked row was
  checked against the run that produced it; **five were wrong and were corrected** (three carrying a
  different molecule's energies, two CASSCF values banked as SC-NEVPT2). Also records the
  `diffuse_active_orbitals` audit and a **parser limitation**: under `! UseSym`, several irrep blocks
  sharing a multiplicity collide in `nevpt2_roots_by_mult` and states are silently lost — read such
  runs from ORCA's own `NEVPT2 TRANSITION ENERGIES` table, which carries an `IRREP` column.
- **`rydberg_orbital_count_cap.md`** — the consolidated finding on Rydberg specs: **the diffuse-orbital
  count is capped by what the state-average can occupy**, not by what the window offers. Five levers
  refuted across five molecules, each under a condition committed before the job ran. **Read to the end
  — the class now has a COUNTER-EXAMPLE and the earlier closures are weaker than they read.**
  `pyridine__s01` *kept* its acceptors because its space was built by **ADDING** five orbitals to the
  parent's converged valence window (`Active 17-23` → `17-28`, `MOREAD` from the parent's own `.gbw`)
  rather than substituting into it; the added MO24 (0.983 diffuse) and MO25 (0.824) carried three
  states through rule G's gate.

  **THE HEADLINE ABOVE HAS BEEN LARGELY OVERTURNED — read the file's 2026-09-01 tail, and
  `early_closure_audit.md` beside it.** The "five levers refuted across five molecules" framing did not
  survive re-examination, and the specific failure was **not** chemical: each closure had reached its
  conclusion from a window that never reached the states in question.

  - **`ZnO__s01` is WITHDRAWN from the record and is now `converged` at 8/8 with 16 states banked.**
    Its a06 row ("window composition, 1 of 6, and that one unoccupied") was never a retention failure:
    one line changed (`nroots 6,6 → 14,14`) retained **four** diffuse orbitals at NOON 0.13–0.14 with
    **15 of 28 roots** occupying them at 7.7–8.6 eV, against a window that had topped out at 5.42 eV.
    Six attempts had varied the *orbitals* and none had widened the average.
  - **`diazete__s01`'s "add-construction refuted" verdict is withdrawn as an interpretation.** Its
    measured facts stand (the five added orbitals did lose diffuse character), but its window topped at
    8.735 eV against probe states at 7.999–8.856 — **one inside, four above**. It therefore no longer
    settles the reopening test for the other specs, which is what it had been cited for.
  - **`nitroxyl__s01`'s "acceptors expelled" framing was wrong about its own output.** Four of five
    added orbitals are retained (by composition — they migrated to MO9–12 while the added MO13–16 came
    back compact) and **nine of sixteen roots occupy them**. `weights[i]` then raised their occupation
    by 47%/49% and moved the count not at all, so the cap is not demand either. It re-closed at 5/8 on
    a self-imposed `≥5 retained` bar that is stricter than rule G's `≥5 added`.

  **The transferable rule is one comparison, and it is free**: before recording a retention failure,
  check the window's top excitation energy against the probe's lowest A/I→V state. Run on three
  molecules it gave three different answers — ZnO stopped 2.3 eV *below* its manifold, diazete *got in
  and stopped*, nitroxyl had *no gap at all*. `ScF__s01` a03 remains a genuine refutation precisely
  because it passes that check: it widened past its probe's Rydberg energies and still lost them.
- **`rydberg_split_base_rate.md`** — the measured base rate, recorded because the hard cases are a
  *tail*, not the pattern. **Read to the end**: its 2026-08-31 headline ("35 converged, 1
  needs_review") is stale and re-measured at the bottom — **59 converged / 6 needs_review of 65 closed
  split specs, ~91%**. The lesson is unchanged and better supported; only the tail grew, one to six.
  The re-measurement also notes that the original denominator selected on `diffuse_active_orbitals`,
  a key `save_state` silently drops, so it covered a subset; counting all `__sNN` specs by status is
  the criterion that does not decay.
- **`results_label_ambiguity.md`** — three audits: `state_label` values that repeat within a spec (the
  information is in the verdicts, the index alone is ambiguous); how much the stamp-based verdict audit
  actually verifies; and a physics check of every singlet/triplet pair sharing a configuration.

## The tools that guard the deliverable

- **`tools/isolation_check.py`** — scans everything this arm *writes* (`molecules/`, `logs/`, `tools/`,
  every `state.json` and `verdict.md`) for anything traceable to the reference benchmark, with a
  recorded per-file baseline so a *new* hit in an already-explained file still flags. Run it each cycle
  rather than a hand-typed grep: the grep it replaced had silently stopped covering `logs/*.md`,
  `tools/*.py` and the verdicts.
- **`tools/verify_banked.py`** — checks every `results.csv` row's energy against the run that produced
  it. Complements, and does not replace, the *character* audit in `banked_row_verification.md`: a row
  can carry the right number under the wrong label, and only the second check looks.
- **`tools/rank_audit.py`** — the *rank* half of that character audit, and the other thing a row can get
  wrong while carrying the right number. Maps every banked row back to its own root and compares the
  recorded excitation rank against `tools/rank_census.py`. Its three non-obvious rules (find the attempt
  from the energies, not from `best_converged_gbw`; accept degenerate matches; match the prose spelling)
  are each there because the naive version was wrong — see `rank_census_audit.md`.
- **`tools/macro_check.py`** — per-macro structural check on a running CASSCF: running-minimum `E(CAS)`,
  `||g||` start/max/**last twelve**, and **sorted-NOON L1 drift**. In a file rather than retyped per
  cycle, because a committed acceptance condition stated in three statistics must be computed the same
  way every time. Two defects found and fixed **2026-09-01**, both of the kind that make a check quietly
  useless rather than wrong:
  - It reported `||g||` **last** only. On `cyanogen_1__s02` a07 that was a lone terminal 1.35e-03 after
    a 500-macro plateau at 8.2-9.5e-03 — reading as a run converging into the wall. It now prints the
    trailing twelve and flags a terminal outlier, but **only against a FLAT tail**: a median test alone
    flags every healthy descent, which a self-test case caught before it shipped.
  - It was **silently blind to `orbstep TRAH`**, which prints none of `E(CAS)=`, `N(occ)=` or `||g||=`.
    The whole COND 1 line was simply absent on TRAH runs — the converger this arm reaches by following
    rule C, so the check was missing on exactly the runs it was most needed for. It now parses the
    `(TRAH MAcro)` line, and says **"NO GRADIENT LINES FOUND — not 'converged', just unparsed"** rather
    than printing nothing.
- **`tools/rule_h_audit.py`** — the two things CLAUDE.md requires on record before rule H may fire, over
  every converged spec, with a **baseline count** (140 as of 2026-09-02). Added because this check had
  been retyped each cycle and came out narrower every time. **Its two halves are deliberately not equal
  and it says so**: the probe half is an **artefact** test (`ORCA TERMINATED NORMALLY` inside a real
  `mcrpa/*.out` — an *aborted* probe leaves an `.out` too, so file-existence is not the test) and has
  never produced a false positive; the census half is a **prose** test, because a census is written as
  narrative, and it carries its own measured false-positive history in the docstring — a fixed
  `ground=/single=/double=` shape flagged **26 of 140** specs whose censuses were simply written in
  English. When the census half flags something, **read the hit before reporting a number**. Every
  self-test string is copied verbatim from a real verdict, including the known-*fail* case
  (`**Rank census** via tools/rank_census.py`) that merely *promises* a census and states no
  distribution — self-invented pass cases are exactly what hid the false positives the first time.

  **Read its count as "every converged spec has a probe that RAN", never as "…whose spectrum could be
  read."** The two are different and ScH demonstrated the gap on 2026-09-02: its probe terminates
  normally — passing this audit — while being entirely unreadable (largest printed contribution
  **3.60516**, where a squared coefficient cannot exceed 1; per-state totals to 16.893; **14 of 15**
  states unnormalisable). Readability is gated per-probe by `tools/read_mcrpa.py`, where the four MCRPA
  gates live, and is deliberately *not* folded into this audit: doing so would reclassify specs on a
  threshold, and this file's whole value is that its probe half contains none.
- **`tools/health.py`** — in-flight triage. Owns jobs by `%Z` workdir (names collide across arms), and
  prints a **bottom-anchored** reconciliation of every spec claiming to run against the live queue, so
  a job that died without a sentinel cannot go invisible.

## Reading a molecule

Start at `runs/<mol_id>/verdict.md` — per TASK.md that is the narrative record, with the sizing
rationale, every attempt's diagnosis and action, the four readbacks at convergence, and the outcome.
`state.json` beside it carries the machine state and a `notes` field with mid-attempt observations.

Molecules split into several specs (`<mol_id>__sNN`) have one verdict each, and the **first entry of a
split spec records why the split happened** on that molecule's own evidence.

## Status (2026-09-04) — SUPERSEDES the 2026-09-01 figures, which are kept below only as history

148 specs — **144 converged, 1 running, 2 `needs_review`, 1 `abandoned`**; **1052 banked states**; **84 of 86
structures have results**. `grounding_type` splits **596 `chemical_intuition` / 456 `literature`**, and
the disclosure invariant still holds in both directions: **no `literature` row has an empty
`grounded_in`**.

**The `needs_review` list is down from eight to three, and the change is the substance of the last
three days.** The six-strong "Rydberg-retention class" this file described has been dissolved:

| spec | then | now |
| --- | --- | --- |
| `ZnO__s01` | `needs_review` | **converged 8/8** — coverage, not retention (`nroots 6,6 -> 14,14`) |
| `nitroxyl__s01` | `needs_review` | **converged 6/8** — reopened when the `>= 5 retained` bar was withdrawn |
| `ScF__s01` | `needs_review` | **converged 8/8** — weights + shifts, on the last attempt |
| `NCO__s01` | `needs_review` | **converged 8/8** — coverage (`nroots 12 -> 24`), on the last attempt |
| `diazete__s01` | `needs_review` | **converged 7/8** — rule C's restart from TRAH's own orbitals |
| `cyanogen_1__s02` | `needs_review` | **still `needs_review` 8/8** — budget genuinely exhausted, counter audited |

**Four of the six were coverage or converger problems wearing a retention problem's clothes.** Three
(`ZnO__s01`, `ZnS__s01`, `NCO__s01`) turned out to be windows that stopped below the acceptor manifold;
the free comparison that finds this — *window top against where the probe puts the acceptor states* —
is now the first thing to run before any retention failure is recorded. `NCO__s01` is the sharpest
case: MO11 sat in its space at 0.808 diffuse through **six** attempts of orbital, rotation, converger
and weighting work with **zero** roots occupying it, and doubling the root count put **eight** roots on
it.

**The remaining open specs — two `needs_review` and one `abandoned`:**

- **`CON`** — **`abandoned`: EXCLUDED by user decision, 2026-09-04. Attempt 0 of 8, no attempt
  consumed.** Its geometry is in Bohr: the two real bonds measure **C–O 0.6262 Å** and **O–N 0.7084 Å**
  as written, and **1.1833 / 1.3386 Å** after x1.8897, with the linear consistency C–O + O–N = C···N
  holding exactly in either unit system — a pure scaling, not corrupt coordinates. (An earlier note here
  called all three pairwise distances "bond lengths"; only two are, since C···N is the end-to-end span.)
  Rescaling was offered and was defensible; exclusion was chosen because a rescaled CON would converge,
  pass all four readbacks and report energies for a molecule nobody asked about — the readbacks are all
  internal to the geometry supplied, so nothing in rules A–H could catch it.
- **`ScH`** — budget exhausted at 8/8; counter audited attempt-by-attempt against `sacct` on 2026-09-03
  and confirmed correct. Its closure carries a positive finding (the singlet solution containing the
  1-Sigma+ state is a demonstrated saddle point) and three items for a human chemist.
- **`cyanogen_1__s02`** — budget exhausted at 8/8, counter likewise audited. It converged on its final
  macro and had no iteration left for ORCA to say so; the named untried lever
  (`casscf_maxiter 500 -> 750` from attempt 08's own `.gbw`) is recorded for a reader with budget.

The two structures without results are **`CON`** (excluded by decision) and **`ScH`** (budget
exhausted). **Neither is a chemistry failure and neither should be read as one.** With CON's disposition
settled, **no item in this arm is awaiting a human.**

**One spec is still running**: `benzoquinone__s01` (3 of 8), a coverage widening after its excision
turned a 4-day timeout into a 13.5 h convergence.

### The 2026-09-01 figures, kept as history

148 specs — 139 converged, 6 running, 3 `needs_review`; 1009 banked states; 84 of 86 structures.
`grounding_type` split 565 / 444. That entry's list of eight `needs_review` specs and its description of
a six-strong Rydberg-retention class are **superseded by the table above** — five of those six have
since converged, and the class as such no longer exists. Its account of the `thiopropynal`/`ScS`
disclosure-invariant catch (13 rows mislabelled as intuition-grounded) still stands and is unaffected.

## 2026-09-03 — `tools/audit_verdicts.py` caught a real gap, and it was in the session's own work

Every decision written this day (six rows: `benzoquinone__s01`, `NCO__s01`, `ScF__s01`,
`cyanogen_1__s02`, `ScH`, `diazete__s01`) went into `verdict.md` **first** and `decisions.csv`
**second**, which is the ordering TASK.md asks for and means no CSV row ever stood without a
per-molecule entry. But they were written as **two separate steps** — a heredoc into `verdict.md`, then
a `csv.writer` call — instead of through `tools/log_decision.py`, which is the *"one helper that writes
both or raises"* TASK.md exists to mandate. The helper also writes a `_logged <ts> · attempt <n>_`
stamp into `verdict.md`; writing by hand skipped it, so **`audit_verdicts.py` flagged all six as
genuine gaps** on its first run of the day.

**Nothing was actually missing** — every entry is present and is longer and more specific than the CSV
row beside it. What was missing is the *verifiability*: the audit had no stamp to match, so it could
not tell a hand-written entry from an absent one, and its output was six false-looking alarms that were
really one true alarm about the process. The stamps have been added from each row's own CSV timestamp,
so the two files agree to the second, and the audit now reports **0 gaps**.

**The transferable point is the one TASK.md already makes and this session proved on itself**: the
reason to route both writes through one helper is not tidiness, it is that a two-step write drifts
silently *in the direction that looks fine*. Both destinations received the content; only the link
between them was lost. Use `tools/log_decision.py`.
