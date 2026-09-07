# SETUP (once) — decision arm

Split out of `TASK.md` because it is one-time work. **It is already done.**
Read this only if something below is missing. `TASK.md` is the file to read on
every resume.

## Current state — verified

| | |
|---|---|
| `code`, `site`, `templates`, `manual`, `database` symlinks | present |
| `env.sh` | present and correct |
| `molecules/`, `runs/`, `logs/` | present |
| `structures/*.xyz` | 86 files |
| runs started | **none** — this is a clean arm |

`logs/` holds `decisions.csv` and `results.csv`. The empty helper directories
`hf_ref/`, `mcrpa/`, `mp2nat/`, `probe/` and the script `code_split_spec.sh`
are staging areas for the run, not setup artefacts.

## What the setup was

- Symlink `code`, `site`, `templates`, `manual` and `database` into `decision/`
  from the repo root (`ln -s ../code decision/code`, etc.) so this arm runs the
  *current* policy code and the *current* `database/literature.csv`, not a
  frozen snapshot.
- Create `molecules/`, `runs/`, `logs/` directly under `decision/`.
- Set `CASSCF_AGENT_BASE_DIR` explicitly. `casscf_agent/config.py` derives
  `BASE_DIR` from `Path(__file__).resolve()`, and `.resolve()` follows a
  symlinked `code/` back to the repo root — so the symlink alone is **not**
  enough to keep runs in this directory:

  ```
  export CASSCF_AGENT_BASE_DIR=/anvil/projects/x-phy250069/Claude/decision
  export PYTHONPATH=$CASSCF_AGENT_BASE_DIR/code
  export PY=/apps/spack/anvil/apps/python/3.9.5-gcc-11.2.0-vtey2yv/bin/python3
  ```

  (System `python3` is 3.6.8 with no dataclasses; `casscf_agent` needs 3.7+.)
  This is `env.sh` — source it before running anything.
- `site/config.json` is per-checkout and gitignored. After symlinking `site/`,
  confirm the repo-root `site/config.json` is filled in — it is shared with
  every other arm; do **not** create a separate one here.

## No index step in this arm

Unlike the target-informed arms, there is nothing to join against an external
spec table. `mol_id` is the `.xyz` stem, unmodified (`acetaldehyde`,
`formaldehyde_1`, `streptocyanine-c3`). Numbered variants of one name are
different geometries; each is its own molecule. Resolving names against a
reference table would itself be a leak — see `TASK.md`'s Isolation section.
