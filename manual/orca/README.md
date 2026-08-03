# ORCA manual chapters

Reference chapters used by the agent to verify keyword syntax before putting
an option in an input file (see the "ORCA manual" section of `../../CLAUDE.md`).

| chapter | version |
| --- | --- |
| 3.13 Complete and Incomplete Active Space SCF (CASSCF and RAS/ORMAS) | 6.1 |
| 3.15 Density Matrix Renormalization Group (DMRG) | 6.1 |
| 3.16 N-Electron Valence State Perturbation Theory (NEVPT2) | 6.1 |
| 7.15 The Complete Active Space SCF (CASSCF) Module | 6.0 |

`text/` holds plain-UTF-8 extractions of the PDFs, one `<<<PAGE N>>>` marker
per page. That is what the agent greps; the PDFs are kept for reading page
context around a hit. Regenerate after adding a PDF:

```
python code/orca_manual_extract.py
```

(needs `pypdf` — the aimdb project's environment has it.)

## Copyright

These chapters are **copyrighted by FACCTs GmbH and the ORCA developers** and
are not ours to redistribute. They are committed here only because this
repository is **private**, which makes this a personal working copy rather
than publication.

**If this repository is ever made public, these files must be removed from
the working tree *and* rewritten out of git history first** — deleting them
in a later commit is not enough, since the blobs remain reachable in every
earlier commit. `.gitignore` carries the same warning.
