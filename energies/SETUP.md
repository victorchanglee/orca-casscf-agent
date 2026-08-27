# SETUP (once) — energies arm

Split out of `TASK.md` because it is one-time work. **Directory setup is done;
the molecule index is NOT.** `TASK.md` is the file to read on every resume.

## Current state — verified

| | | |
|---|---|---|
| `code`, `site`, `templates`, `manual`, `database` symlinks | present | done |
| `env.sh` | present | done |
| `molecules/`, `runs/`, `logs/` | present | done |
| `structures/*.xyz` | 197 files | — |
| `sc_nevpt2.csv` | present | — |
| **`logs/mol_index.csv`** | **absent** | **still to build** |
| runs started | none | clean arm |

## Directory setup — done

Symlink `code`, `site`, `templates`, `manual` into `energies/` from the repo
root so the current policy code and ladder run, not a stale copy.
`molecules/`, `runs/`, `logs/` live here under `energies/`. Set
`CASSCF_AGENT_BASE_DIR` explicitly — a symlinked `code/` otherwise resolves
back to the repo root:

```
export CASSCF_AGENT_BASE_DIR=/anvil/projects/x-phy250069/Claude/energies
export PYTHONPATH=$CASSCF_AGENT_BASE_DIR/code
export PY=/apps/spack/anvil/apps/python/3.9.5-gcc-11.2.0-vtey2yv/bin/python3
```

That is `env.sh` — source it before running anything.

## Step 0 — build the molecule index (NOT DONE)

`sc_nevpt2.csv` has **84** distinct `molecule` names; `structures/` has **197**
`.xyz`. Names don't always match literally, and several molecules have numbered
geometry variants (`acetylene_1/2/3`, `BH_1/2`, `cyanoacetylene_1/2`,
`cyanogen_1/2`, `diazomethane_1/2`, `formaldehyde_1/2`, `ketene_1/2`,
`nitrosomethane_1/2`, `thioformaldehyde_1/2`, …).

Build `logs/mol_index.csv` — `csv_name, structure_file, resolution_note` —
mapping each `sc_nevpt2.csv` molecule to the one geometry file it refers to,
resolved **by formula and connectivity alone**: `alch2` → `AlCH2.xyz`, `bef` →
`BeF.xyz`, `c2` → whichever carbon-dimer file matches by formula.

For a numbered pair there is no reference character to disambiguate by, so
resolve from the geometry itself (bond lengths and angles consistent with a
neutral vs charged species; the more common isomer for a bare formula) and
**record the reasoning**. Where genuinely ambiguous, say so rather than
guessing, and mark that molecule `needs_review` at Step 0 rather than picking
arbitrarily.

Most structure files have no `sc_nevpt2.csv` rows at all — 197 against 84 — and
are simply out of scope. Don't invent a target for them.

**Once built, `logs/mol_index.csv` is the queue**, not a directory glob. A
sibling arm found 19 stray `.xyz` sitting in its queue directory with no
corresponding spec; a glob would have spent attempt budget on them. If you do
glob, cross-check the count against the index.

## A check worth running if the index is ever rebuilt

Anything copied or derived from `structures/` must either match its source
byte-for-byte or carry a written note saying how and why it differs. In a
sibling arm, 27 geometries legitimately differ from the published files
(documented repairs to a flipped coordinate sign and to bohr/Ångström scaling)
— and an *undocumented* divergence would be a silent change to a control, with
every downstream number wrong and nothing failing.
