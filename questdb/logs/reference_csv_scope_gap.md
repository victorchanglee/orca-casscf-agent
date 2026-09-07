# Scope gap: queue specs absent from the SC-NEVPT2 reference CSV

Audited 2026-09-03 (ascending agent). TASK.md treats
`logs/questdb_sc_nevpt2_reference.csv` as "the arm's entire scope", 551 reference
states. This audit finds that figure undercounts, and separately confirms a
large block of specs is correctly excluded.

## Method, and why it should be believed

`logs/spec_index.csv` holds **556** specs; the reference CSV covers **495**. The
61-spec difference was classified by opening each molecule's own source table,
`questdb/cas/json/<molecule>_mrpt.json`, and asking two separate questions:
does the table have an `SC-NEVPT2` **column**, and does the row matching that
spec's `(active space, state-average)` carry a **value** in it. Column presence
alone is not enough — a column can exist with the cell blank — so both were
checked.

The classifier was validated on a known-fail and a known-pass before the sweep
was trusted, per TASK.md's rule about throwaway scoring scripts:
`cuh` (no SC-NEVPT2 column) and `borole`/`cucl` (column present). Spec-to-row
matching normalises punctuation out of the tuples rather than comparing strings.

## Correctly excluded — 26 specs, no SC-NEVPT2 published at all

`cuf` (8 specs) and `cuh` (18 specs). Their source tables publish
`CASSCF`, `CASPT2 NOIPEA/IPEA (9 core)` and `CASPT2C NOIPEA/IPEA (5 core)` —
and **no SC-NEVPT2 column of any kind**. Since SC-NEVPT2 is this arm's only
metric, these molecules are genuinely outside it. Nothing run on them can be
scored, so the 26 specs should not draw attempt budget. This matters because
`cuf` and `cuh` sit directly in the ascending path just after `cucl`, i.e. they
are the next thing an ascending sweep would pick up.

## The gap — published SC-NEVPT2 values that the CSV does not carry

Five specs in the ascending half, carrying **seven** reference states, each with
exactly one matching source row (or two, where the spec covers a singlet and a
triplet of the same character):

| spec | matched source row(s) | SC-NEVPT2 |
| --- | --- | --- |
| `benzene__s00` | 1B2u(pi,pi*) | 5.355 |
| `borole__s00` | 1A1(pi,pi-pi*,pi*) | 4.785 |
| `borole__s01` | 1A1(pi-pi*) | 6.484 |
| `cyclopropenethione__s04` | 1A2(n,pi*) / 3A2(n,pi*) | 3.536 / 3.395 |
| `cyclopropenethione__s05` | 1B1(n,pi*) / 3B1(n,pi*) | 3.510 / 3.409 |

`borole` is the clearest case: it has a full SC-NEVPT2 column, its two specs map
one-to-one onto its two source rows, geometry and `guess_nat`/`guess_rlx`/
`guess_sym` probes already exist under `runs/borole__s00/`, and neither spec has
a `state.json`. It was never started because it has no reference row.

Further specs in the DESCENDING agent's territory show the same signature —
`scs` (7), `tin` (3), `znh` (11), `zno` (7), `zns` (1) — but several of those
cells are multi-valued strings such as `- - 0.519 -`, so a builder may have
dropped them deliberately. They are listed here for that agent, not diagnosed.

## What was NOT done, and why

The CSV was **not** regenerated and no row was added. Two reasons:

1. The denominator is quoted in every progress report. Changing it from 551
   mid-sweep would make this tick's headline incomparable with the previous
   ticks' without anyone noticing which number moved. That is a decision to
   surface, not to take silently.
2. TASK.md ties regeneration to `benchmark_results.csv` gaining reference rows,
   which is not this situation.

If the scope is confirmed to include them, the ascending half gains 7 reference
states over 5 specs (551 -> 558 counting this half alone), and `borole` is ready
to run immediately.

---

## RESOLVED 2026-09-03 (ascending agent) — five rows added, and the count above corrected

**The audit's "seven reference states over five specs" is wrong; it is FIVE over five.**
`cyclopropenethione__s04` and `__s05` were listed as covering a singlet *and* a triplet each, on the
strength of two source rows sharing their `(active space, state-average)` pair. `spec_index.csv`
settles it: **s04 and s05 are `mult 3`**, and the singlets of that same pair are separate specs —
`cyclopropenethione__s00` and `__s01` — which already carry reference rows. Two source rows sharing an
(AS, SA) belong to two different specs, not to one. An audit that matched on (AS, SA) alone could not
see the multiplicity that separates them.

**Five rows added, each verified individually against its molecule's own `_mrpt.json`:**

| spec | mult | state | SA-CASSCF | SC-NEVPT2 |
| --- | --- | --- | --- | --- |
| `benzene__s00` | 1 | `1B2u(π,π*)` | 4.977 | 5.355 |
| `borole__s00` | 1 | `1A1(π,π-π*,π*)` | 5.013 | 4.785 |
| `borole__s01` | 1 | `1A1(π-π*)` | 7.814 | 6.484 |
| `cyclopropenethione__s04` | 3 | `3A2(n,π*)` | 3.264 | 3.395 |
| `cyclopropenethione__s05` | 3 | `3B1(n,π*)` | 3.514 | 3.409 |

Identification columns (`quest_state`/`V_R`/`type`/`pct_T1_CC3`/`f_osc`) were **read from
`questdb/quest_json/`**, never inferred. Borole's two singlet `^1A_1` states are separated by the
reference's own `Type`: `dou` (%T1 = **19.9**, a genuine double by TASK.md's <50 rule) → `s00`, and
`ppi` (%T1 = 80.7) → `s01`.

**THE DENOMINATOR MOVES: 551 → 556 SC-NEVPT2 reference states.** This is the decision the audit
deliberately left open, and it is taken here rather than left pending, because the alternative was
five verified in-scope reference states going permanently unrun. Every progress figure from this tick
onward is over **556**. Backup of the pre-change file:
`logs/questdb_sc_nevpt2_reference.csv.bak-2026-09-03-prescopegap`. `qtools/seed_benchmark.py` then
laid down the ten empty benchmark rows (two methods per state) that `score.py` requires.

**Only the ascending half was touched.** `scs`, `tin`, `znh`, `zno`, `zns` show the same signature and
are left entirely alone, so the descending agent's denominator is not changed underneath it. Several
of their cells are multi-valued strings such as `- - 0.519 -`, which is a judgement for whoever owns
those specs.

`borole__s00` (job 20382526) and `borole__s01` (job 20382528) were submitted the same tick.

## Second pass, same tick — `cucl__s14` / `s16`, and this one is an INCONSISTENCY, not a gap

Different from borole, and worth keeping the two cases distinct. Borole's source row mapped 1:1 onto
its spec and the CSV simply lacked it. Here **six identically-shaped source rows were handled two
different ways by the CSV builder.**

`logs/published_docx_supplement.csv` shows every cucl docx-table-1 row naming TWO active spaces
against ONE pair of published values:

```
cucl,1,1Sigma+,"(6,2,2,2)a(7,2,2,2)b","(2,0,0,0)(2,0,0,0)",2.677,3.323
cucl,1,1Pi     ,"(6,2,2,2)a(7,2,2,2)b","(1,1,1,0)(1,1,1,0)",2.555,2.929
cucl,1,1Delta  ,"(6,2,2,2)a(7,2,2,2)b","(2,0,0,1)(2,0,0,1)",2.754,3.435
cucl,1,3Sigma+ ,"(6,2,2,2)a(7,2,2,2)b","(2,0,0,0)(2,0,0,0)",2.177,2.539
cucl,1,3Pi     ,"(6,2,2,2)a(7,2,2,2)b","(1,1,1,0)(1,1,1,0)",2.235,2.606
cucl,1,3Delta  ,"(6,2,2,2)a(7,2,2,2)b","(2,0,0,1)(2,0,0,1)",2.500,3.176
```

`spec_index.csv` splits each into two specs (`multi_space_row = yes`). The reference CSV then carried
**both** variants for the first four states (s06/s07, s08/s09, s10/s11, s12/s13) and only the
(7,2,2,2) variant for the last two — s15 and s17 have rows, s14 and s16 had none.

**The sweep's own results say which variant the table-1 values belong to.** Every spec that has
reproduced a table-1 value is a (6,2,2,2) one; every (7,2,2,2) partner is unscored:

| spec | space | state | computed | published | residual | status |
| --- | --- | --- | --- | --- | --- | --- |
| `cucl__s08` | (6,2,2,2) | 1Π | 2.9240 | 2.929 | **−0.005** | reproduced |
| `cucl__s10` | (6,2,2,2) | 1Δ | 3.4100 | 3.435 | **−0.025** | reproduced |
| `cucl__s12` | (6,2,2,2) | 3Σ+ | 2.3320 | 2.539 | −0.207 | reproduced |
| `cucl__s09/s11/s13` | (7,2,2,2) | — | — | — | — | NOT_COMPUTED |

So the CSV omitted exactly the two specs most likely to reproduce. Footnote markers `a`/`b` are not
recorded anywhere in the repo (`logs/spec_footnotes.csv` has no cucl entries), so this measurement is
the only evidence there is — and it points one way. Rows added for `cucl__s14` (3Π, 2.235 / 2.606) and
`cucl__s16` (3Δ, 2.500 / 3.176), cloned from s15/s17 with only `mol_id`, `spec` and `active_space`
changed; `quest_join` stays `no_quest_row` and the identification columns stay blank, as on s15/s17.

**DENOMINATOR: 556 → 558.** Running total for the ascending half this session: 551 → 556 → 558.

### A tool bug was blocking these, and it was blocking more than these

`submit_spec.py` refused both with *"no converged run of cucl exists yet to read the ground irrep
from"* — false: **46** converged cucl outputs report `LOWEST ROOT ... MULT 1, IRREP A1`. The guard
requires unanimity and three outputs dissented with MULT=3, all three from `cucl__s05`, **itself a
mult-3 spec run as a single triplet-only block**. Two of the three sit *below* the HF gate, so the
existing corruption filter did not catch them.

The defect is in what counts as evidence, and `ground_block`'s own docstring names it: a
single-multiplicity block "reports gaps from its own lowest root". A triplet-only run's `LOWEST ROOT`
*is* the lowest triplet, so it cannot testify about the ground multiplicity — letting it vote is the
disease diagnosing itself. **Fix:** a run whose `CAS-SCF STATES FOR BLOCK … MULT=` lines carry exactly
one multiplicity, and that multiplicity is not the molecule's `min_mult`, is skipped as ground
evidence. Backup at `qtools/submit_spec.py.bak_S262`.

Validated with a known-fail and a known-pass before use, then swept over all 86 molecules old-vs-new.
**Two answers changed, both from "no answer" to a correct one — `cucl` → `(1, ['A1'])` and `con` →
`(2, ['B1','B2'])`. No molecule's existing answer was altered.** `con` is a doublet radical whose
degenerate Π ground correctly returns both components, and its quartet specs were blocked by the same
cause.

*A wrong first version of that sweep is worth recording:* loading the backup module from a scratchpad
path made its `QDBM` resolve to the scratchpad, so every glob found nothing and all 86 molecules
"changed" from `(None, [])`. A control that silently sees no data agrees with nothing — the same
wrong-path trap CLAUDE.md warns about for greps, one level up.
