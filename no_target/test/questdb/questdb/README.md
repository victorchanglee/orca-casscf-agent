# QUEST benchmark set (held out for validation)

`questdb.csv` and `structures/` are generated from the **QUEST database**
(<https://github.com/pfloos/QUESTDB>) by `code/questdb_ingest.py`. Do not edit
them by hand — regenerate instead:

```
python code/questdb_ingest.py --clone                  # fetch a fresh QUESTDB
python code/questdb_ingest.py --source /path/to/QUESTDB  # or use a local checkout
```

QUEST is licensed **CC BY-SA 4.0**. Attribution is required wherever these
numbers are reused, and derived data must be shared under the same licence.
Cite the QUEST papers, not this file.

**Held out.** This set lives under `test/` because it is a validation
benchmark: the agent must not consult it while making active-space,
expansion, or state-ordering decisions. Scoring the agent against QUEST only
means something if QUEST was invisible to the agent while it decided —
consulting it during a run would turn the benchmark into a self-fulfilling
check. Use it after the fact, on finished results. See "Databases" in
CLAUDE.md.

If a QUEST value would have changed a decision, that fact belongs in
`database/literature.csv` with its own primary citation — add it there rather
than reaching into `test/`.

## What was ingested

- **571 rows** from `data/cas/json/*_mrpt.json` (86 molecules) — the active
  space and state-averaging scheme behind every CASSCF-based QUEST number,
  with the resulting CASSCF / CASPT2 / NEVPT2 / CASPT3 excitation energies.
- **67 rows** from `data/json/TM/*.json` (11 transition-metal diatomics of Cu,
  Sc, Ti, Zn) — the near-FCI theoretical best estimates those methods are
  benchmarked against, plus coupled-cluster values.
- **94 geometries** copied verbatim from `geometries/xyz/` into
  `structures/`. Angstrom, ORCA-ready; line 2 carries QUEST's own
  provenance (name, CAS number, level of theory the geometry was optimised at).
  QUEST asks that they be used without modification.

## Columns

| Column | Meaning |
| --- | --- |
| `molecule` | QUEST's own name; matches the `.xyz` stem for TM rows |
| `record_type` | `cas_active_space` or `tm_reference` — which source the row came from |
| `subset` | `CAS` or `TM` |
| `state` | state label as printed, e.g. `1A’’(n,pi*)`, `^1Sigma^+` |
| `spin` | multiplicity (TM rows only) |
| `transition_type` | orbital character, e.g. `ppi`, `n3s`, `3d4s`, `dou` |
| `irrep_labels` | irreps the two tuples below are indexed by, e.g. `a1,b1,b2,a2` |
| `active_space_irreps` | active orbitals per irrep, verbatim |
| `active_space_norb` | sum of that tuple |
| `active_space_nel` | **always empty** — QUEST does not state electron counts |
| `state_average_irreps` | states averaged over, per irrep |
| `casscf_eV` … `pc_nevpt2_eV` | multireference excitation energies, eV |
| `cc3_eV` … `ccsdtq_eV` | coupled-cluster values, eV (TM rows) |
| `tbe_avtz_eV`, `tbe_method` | theoretical best estimate and the composite scheme behind it |
| `safe` | `Y` if QUEST considers the TBE accurate to ~50 meV |
| `structure_file` | file(s) in `structures/`; `;`-separated when QUEST deposits several geometries for one molecule |
| `source_file` | path within the QUESTDB repo the row came from |
| `notes` | anything that had no column — see below |

## Reading the data honestly

Values are copied, never inferred. Three consequences worth knowing before
using this table:

- **`active_space_nel` is empty everywhere.** QUEST states active spaces as
  orbitals per irrep and leaves electron counts to the papers. An `(nel, norb)`
  pair cannot be recovered from this file alone.
- **21 rows have an empty `active_space_norb`.** Their cell holds several
  active spaces at once (e.g. ZnO's `(3,2,2,0)a (4,2,2,0)b (6,3,3,1)c
  (8,4,4,2)d`), and which one goes with which method is only stated in the
  paper's footnotes. The sizes are listed in `notes` as
  `active_space_norb variants: 7;8;13;18` rather than one being picked.
- **`notes` carries every off-schema method.** Non-default frozen-core
  variants, `CASPT2C`, `MS-`/`XMS-PT2`, and `QD-NEVPT2` appear there verbatim
  as `header=value`. Where a molecule has both a default and a tighter-core
  variant, the canonical column holds the first (default) one and the note
  names which header it came from.

Symbol-font glyphs that QUEST's tables carry in the Unicode private-use area
are rewritten on ingest: `π` and `²` (so `(n,π*²)` reads `(n,pi*^2)`). One
header reads `PV-NEVPT2` (butadiene); it is read as `PC-NEVPT2` and the row is
flagged in `notes`.
