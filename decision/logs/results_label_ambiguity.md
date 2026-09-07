# Non-unique `state_label` in `results.csv` — audited 2026-08-31, NOT repaired

## What was audited

A full data-integrity pass over `logs/results.csv` (929 rows, 129 molecules). Everything TASK.md
requires holds:

| check | result |
| --- | --- |
| rows missing `grounding_type` | **0** |
| `chemical_intuition` rows carrying a citation | **0** |
| `literature` rows lacking a citation | **0** |
| `method` other than `SC-NEVPT2` | **0** |
| `computed_eV` negative, unparseable, or > 30 eV | **0** |
| rows whose `outcome` is not `converged` | **0** |
| duplicate `(mol_id, state_label)` with **identical** energies | **0** — nothing is double-banked |

`grounding_type` splits 507 `chemical_intuition` / 422 `literature`, and the disclosure rule holds
exactly in both directions.

## The one gap

**15 `(mol_id, state_label)` pairs repeat.** Most are legitimate: a degenerate term genuinely produces
two or three rows sharing its symbol — `cyanogen_1__s01`'s `3Piu (B2u/B3u)`, `beryllium__s01`'s
`1D MIXED valence/Rydberg (three-fold)`. Every group has **distinct energies**, so no state is banked
twice.

In **7 groups**, however, `ci_character` does not distinguish the rows either — several read only
"singlet single". Those rows are separable **by energy alone**:

| spec | label | n | energies (eV) |
| --- | --- | --- | --- |
| `borole__s01` | S RYDBERG | 7 | 7.012, 7.157, 7.233, 7.562, 7.661, 7.809, 8.669 |
| `cyclopentadiene__s01` | S RYDBERG | 6 | 6.009, 6.631, 6.687, 6.796, 7.242, 7.288 |
| `cyclobutadiene__s01` | S RYDBERG | 5 | 5.677, 5.763, 6.315, 6.519, 6.887 |
| `hexatriene__s01` | S RYDBERG | 5 | 6.027, 6.263, 6.795, 6.812, 7.557 |
| `hexatriene__s01` | S MIXED valence/Rydberg | 3 | 5.871, 7.431, 8.032 |
| `butadiene__s01` | S RYDBERG | 3 | 6.825, 6.972, 7.712 |
| `acrolein__s01` | S RYDBERG | 3 | 7.263, 7.763, 7.956 |
| `acrolein__s01` | T RYDBERG (individual assignment unclaimed) | 2 | 7.244, 7.873 |
| `ZnO` | 3 (pi -> pi\*), non-degenerate | 2 | 4.324, 4.495 |

## Why it matters, and why it is not severe

It matters because CLAUDE.md is explicit that states must be matched **by character, never by energy
order** — and a reader given seven rows all labelled `S RYDBERG` has only energy order left. That is the
pairing failure the policy names.

It is not severe because **the information exists**: the per-state donor→acceptor assignments are
recorded in each spec's `verdict.md` (e.g. `borole__s01`: `| 4 | 7.012 | MO16 -> MO20 | Rydberg |`), and
TASK.md designates the verdict as *"the narrative record, not the CSV"*. Nothing is lost; the **index**
alone is ambiguous, not the record.

`acrolein__s01`'s label is the honest case and reads correctly as written — "individual assignment
unclaimed" says the per-state assignment was deliberately not made, so a generic label is the accurate
one there and should stay.

## Why it was NOT repaired

Enriching `ci_character` from the verdicts would mean scraping **seven heterogeneous verdict formats**
and rewriting banked rows. A trial extraction recovered only 2 of 7 rows from `borole__s01` (its table
carries a leading index column and bold markers), 2 from `hexatriene__s01`, and **none** from
`cyclopentadiene__s01`, `butadiene__s01`, `acrolein__s01` or `ZnO`. That is exactly the throwaway-script
situation CLAUDE.md records as the source of *every* false verdict in a scoring pass — against a target
of 929 banked rows, where a mis-joined row would be worse than an ambiguous label.

The proportionate action is to record the gap precisely, which is what this file is.

## If it is repaired later

Take the assignment from the spec's own `verdict.md` per state, keyed on the **energy** (which is
unique within every affected group), and change **only** `ci_character` — never `mol_id`,
`state_label`, `computed_eV`, `method`, `grounding_type`, `grounded_in` or `outcome`. Back up
`results.csv` first and assert the row count is unchanged afterwards. Leave `acrolein__s01`'s
"individual assignment unclaimed" rows alone.

---

# Audit coverage — checked 2026-08-31

## The stamp-based audit verifies far less than "0 genuine gaps" suggests

`tools/audit_verdicts.py` matches a same-day `_logged` stamp in `verdict.md` against each
`decisions.csv` row. Run over every day of the sweep it reports **0 genuine gaps** — but its coverage is
narrow, because entries written before `log_decision.py` began stamping are excused as *unverifiable*
rather than checked:

| day | specs with rows | unverifiable |
| --- | --- | --- |
| 2026-08-28 | 44 | **44** |
| 2026-08-29 | 54 | **54** |
| 2026-08-30 | 83 | 37 |
| 2026-08-31 | 19 | 0 |

So of 154 specs appearing in `decisions.csv`, only ~19 are actually verified by the stamp. "0 genuine
gaps" is true and much weaker than it reads.

## A stronger structural check, and what it found

Independent of stamps: **does every `mol_id` in `decisions.csv` have a `runs/<mol_id>/verdict.md` at
all?** That flagged **7**:

`__process`, `BeF`, `BeH`, `acetaldehyde`, `acetone`, `acrolein`, `allyl`

**All seven are explained, and nothing is unaccounted for:**

- **`__process`** is a deliberate meta-entry — a 2026-08-28 throughput review logged at the process
  level rather than against a molecule. It has no `verdict.md` by design.
- The **six molecule names** are the sweep's earliest work (2026-08-28), run before the `__sNN`
  convention existed. `decisions.csv` records the cause at the time:
  *"process slip: verdict.md write raised FileNotFoundError (runs/BeH did not exist)"*. Those specs
  were later restructured into `__s00` (valence) and `__s01` (Rydberg), and **every one has a full
  `__s00` verdict.md (15–46 kB), a `state.json`, and banked results**. The bare names are orphaned
  labels in `decisions.csv`, not missing records.

Verified count: 7 flagged, 6 resolved to a `__s00` spec, 1 deliberate meta-entry, **0 genuinely
unaccounted**.

## Completeness of the deliverable

**84 of 86 structures have at least one banked state.** The two without are `CON` (geometry appears to
be in Bohr — a human decision, deliberately not made autonomously) and `ScH` (attempt budget exhausted).
Both are `needs_review` with a specific recorded reason, which is the correct terminal state.

## Recommendation

The bare-name rows are harmless but misleading to a later reader, since the `mol_id` column no longer
resolves to a directory. **Do not rewrite them** — they are the true historical record of what was
decided under those names, and editing an append-only log to tidy a label would be worse than the
label. This note is the pointer instead.

---

# Physics audit — triplet vs singlet of the same excitation, 2026-08-31

CLAUDE.md names a free consistency test: *"a triplet cannot lie above the singlet of the same orbital
excitation."* Applied across all 952 banked states — matching singlet/triplet pairs by dominant
configuration string, or by donor→acceptor where the configuration was not recorded.

**415 rows carried a parseable excitation signature; 129 groups held both a singlet and a triplet;
12 showed the triplet above the singlet.** All twelve are explained, and none is an error in the data:

| molecule | T − S | wt(S) | wt(T) | reading |
| --- | --- | --- | --- | --- |
| `nitrosomethane_1__s01` | +0.265 | 0.662 | 0.900 | singlet strongly mixed |
| `thiopropynal__s01` | +0.236 | 0.634 | 0.820 | singlet strongly mixed |
| `furan__s01` | +0.207 | **0.565** | **0.879** | singlet strongly mixed |
| `triazine` | +0.092 | 0.486 | 0.453 | **both** states heavily mixed |
| `cyclopropenone__s01` (×2) | +0.078, +0.044 | — | — | Rydberg scale |
| `cyclopropenethione__s01` | +0.033 | 0.869 | 0.961 | Rydberg scale |
| `formaldehyde_1__s01` | +0.024 | — | — | Rydberg scale |
| `pyrazine` | +0.021 | 0.778 | 0.769 | Rydberg scale |
| `pyridine` | +0.017 | 0.810 | 0.797 | Rydberg scale |
| `cyanoacetylene_1` | +0.011 | — | — | Rydberg scale |
| `tetrazine__s01` | +0.008 | 0.949 | 0.958 | Rydberg scale |

**Two mechanisms, both physical.**

*Small inversions (≤0.092 eV).* The singlet–triplet splitting of an excitation is set by the exchange
integral between donor and acceptor. For a Rydberg acceptor the overlap — and so K — goes to zero, the
gap collapses toward zero, and state-averaging noise of tens of meV can invert the order. Eight of the
twelve are at this scale, and all involve verified-diffuse acceptors.

*Large inversions (0.21–0.27 eV).* In every case the **singlet is markedly more mixed than its
triplet partner** (dominant weights 0.565–0.662 against 0.820–0.900). Configuration interaction with
neighbouring singlet roots pushes it down. These are not "the same orbital excitation" in the sense the
test assumes.

## The methodological point, which is the useful output

**A dominant-configuration match is only meaningful when both states are actually dominated by that
configuration.** Comparing a 0.565-weight singlet against a 0.879-weight triplet compares a mixture
with a clean state. Any downstream pairing that keys on the dominant configuration should also check
that the two weights are comparable — otherwise it will read ordinary configuration interaction as a
mis-assignment, which is exactly what this audit would have concluded had it stopped at the energies.

`furan__s01` is worth noting separately: it was the one case my script could not classify, purely
because its `ci_character` strings record the acceptor and its diffuseness but no CI weight. The weight
was in the run output all along. That is a small argument for recording the dominant weight in every
banked row, not just most of them.

---

# Rule-H prerequisite audit — 2026-08-31, at full structure coverage

Run when all 86 structures first had a spec (132 converged / 13 running / 3 needs_review, 148 specs).
TASK.md's definition of finished requires, per spec: four readbacks passed, **rule G's MCRPA probe
run**, and **rule E's rank census recorded**. CLAUDE.md makes the same two a precondition for rule H
firing at all, *"however it came out"*.

## Result: 0 genuine gaps

**84 of 86 structures have a completed rule-G probe job** (`JOB_FINISHED` present, `ORCA TERMINATED
NORMALLY`, states printed). The two without are exactly the two molecules that never reached a
converged spec — `CON` (geometry appears to be in Bohr; a human decision, deliberately not taken
autonomously) and `ScH` (attempt budget exhausted at 8/8). Both are `needs_review`, which is the
correct terminal state and does not require the probe.

Rank census: recorded for every converged spec.

## The audit's own method was wrong four times over, and that is the useful part

The first pass grepped each spec's `verdict.md` for `mcrpa` and for `rank census`. It reported
**21 specs with no probe** and **1 with no rank census**. **Every one of those 22 flags was false**:

| cause | count | example |
| --- | --- | --- |
| probe recorded in the **parent** spec, not the split | 17 | `BeF__s01`'s probe is what motivated the split, so it is written up in `BeF`'s verdict |
| verdict says **"the probe"** / **"RPA"**, never the string `MCRPA` | 4 | `ketene_1__s01`: *"MO17 = 0.425 here against **0.427 in the probe**"* — the probe ran, was scored, and its number is quoted |
| phrase split across a **line break** | 1 | `cyanoformaldehyde`: `rank\ncensus **zero rank-2 doubles**` |

A 100% false-positive rate. This is precisely the failure CLAUDE.md records as the source of *every*
false verdict in a scoring pass — *"a bug in throwaway Python written to check a batch of runs, not a
chemistry mistake"* — and TASK.md's stated remedy would have caught it immediately: **never trust a
derived classifier before running it against one known-pass and one known-fail case.** Had the regex
been run against `ketene_1__s01` (known to have used a probe, since its verdict quotes the probe's own
diffuseness value) it would have failed on the first case tried.

**What replaced it, and why that one is sound:** check for the *artefact* rather than for prose about
the artefact — a probe directory containing `JOB_FINISHED` and an output with `ORCA TERMINATED
NORMALLY`. That is a fact on disk with no wording, no line-wrapping and no parent/child scope to get
wrong. The general form: **audit the thing, not the sentence describing the thing.**

## Isolation, same cycle

Denylist scan over decision artefacts (`molecules/*.json`, `logs/*.csv`, `runs/*/verdict.md`,
`runs/*/state.json`) returned three hits on `cas_docx`, all of them the **same** record:
`cyanogen_1`'s documented *refusal* of literature row `[W7128057212-ao]`, which quotes TASK.md's own
wording to explain why a row whose active spaces come "from the benchmark tables" is inadmissible even
though its DOI is not on the named list. That is isolation working as intended, not a leak.
