# State-average audit, all 472 specs with run directories — 2026-09-04

Run with the arm's own tool, not a fresh script:

    python qtools/sa_match.py <every mol_id in the reference CSV that has runs/<id>/>

    389 ok      5 DEVIATES      78 n/a

## The five deviations — all in the descending agent's range, NOT touched

    scf__s02    published 2 roots (SA 2,0,0,0), ran 3 over all blocks (3 in 1 block of mult 1)
    sch__s02    published 2 roots (SA 2,0,0,0), ran 3 over all blocks (3 in 1 block of mult 1)
    sch__s07    published 5 roots (SA 1,2,2,0), ran 9 over all blocks (8 in 2 blocks of mult 3)
    zno__s12    published 2 roots (SA 1,0,0,1), ran 6 over all blocks (6 in 2 blocks of mult 1)
    zns__s03    published 2 roots (SA 1,0,0,1), ran 3 over all blocks (3 in 2 blocks of mult 1)

Recorded here rather than acted on: `s`–`z` is the descending agent's territory and these are its
specs. The precedent for why they matter is in `sa_match.py`'s own docstring — `thiophene__s00`
carried the sweep's largest clean residual (+3.700 eV) purely because seven attempts ran `nroots 8`
against a published 3; running the published count moved it to +0.012 at CASSCF.

## The n/a bucket is the blind spot, and it is 78 specs

| reason | count |
| --- | --- |
| symmetry off — published per-irrep SA unreproducible by construction | 51 |
| not finished (latest attempt in flight) | 27 |

The **27 "not finished"** are the ones worth knowing about: `check()` refuses a spec whose latest
attempt has not landed, even though the comparison it performs reads only the rendered `.inp` and
needs no output at all. So a spec can run an unchecked state-average for as long as it keeps having
a job in flight.

Checked by hand for the 14 in the ascending range, calling `sa_match.run_blocks()` /
`sa_match.published()` directly:

- **9 ok**: `cucl__s00/s01/s03/s04`, `imidazole__s02`, `methylenecyclopropene__s05`,
  `naphthalene__s00`, `nitrous_acid__s01`, `octatetraene__s00`.
- **5 with no input at all**: `cucl__s11/s13/s15/s17`, `cyanogen__s03` — deliberately closed
  control-duplicates of sibling specs (identical state, space, state-average, multiplicity and
  geometry), which take the sibling's computed value and were never rendered. Correct, not a fault.

The remaining 13 are in the descending range.

## A trap this audit walked into, recorded so the next reader does not

`sa_match.py`'s module docstring says a prepended ground block "is excluded from the sum". The S241
comment inside `check()` overrides that: the block **consumes** one of the published slots, and
excluding it while still comparing against the published TOTAL manufactured 19 false deviations
before it was fixed. Acting on the docstring, I briefly "corrected" `methylenecyclopropene__s05`
from `nroots 1,3` to `1,4` and had to cancel and revert — `1,3` gives 4 roots over all blocks, which
is the published (4,0,0,0). **Call `run_blocks()` and `published()` and compare the numbers; do not
reason from the prose.**
