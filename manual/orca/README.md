# ORCA manual chapters

Reference chapters used by the agent to verify keyword syntax before putting
an option in an input file (see the "ORCA manual" section of `../../CLAUDE.md`).

`text/` is what the agent greps. It now has two kinds of file, from two
sources.

## HTML-sourced (current, preferred)

Fetched from the ORCA 6.1 manual at `orca-manual.mpi-muelheim.mpg.de`, in two
groups.

**Model chemistries** — the methods the agent chooses between:

| § | topic |
| --- | --- |
| 3.13 | Complete and Incomplete Active Space SCF (CASSCF and RAS/ORMAS) |
| 3.14 | Iterative Configuration Expansion CI (ICE-CI) |
| 3.15 | Density Matrix Renormalization Group (DMRG) |
| 3.16 | N-Electron Valence State Perturbation Theory (NEVPT2) |
| 3.17 | Complete Active Space Perturbation Theory (CASPT2, CASPT2-K) |
| 3.18 | CAS-DFT |
| 3.19 | MRCI |

**Essential elements** — the machinery every input needs regardless of
method. This is what grounds the keywords on the `!` simple-input line:

| § | topic |
| --- | --- |
| 2.1 | Input format |
| 2.2 | Coordinates (the `* xyzfile charge mult file` geometry line) |
| 2.3 | Basics |
| 2.5 | Parallel (`%PAL NPROCS`) |
| 2.6 | SCF (`SlowConv`, `VerySlowConv`, `SOSCF`, `TRAH`) |
| 2.7 | Basis sets |
| 2.8 | RI approximations (`RIJCOSX`, `AutoAux`) |
| 2.9 | Numerical integration (`DEFGRID1/2/3`) |
| 2.12 | Relativistic (`DKH`, `x2c`, `picturechange`) |
| 2.19 | Symmetry (`UseSym`, point-group detection, symmetry-adapted orbitals) |
| 2.20 | Initial guess and restart (`GuessMode`, `MORead`, `%scf rotate`) |
| 3.9 | MP2 (natural-orbital guess construction for per-irrep active spaces) |
| 5.1 | Population analysis (the Löwdin per-MO tables rule D reads, and the `%output` print flags that control them) |
| 5.2 | Natural Bond Orbital analysis (documented only — `gennbo` is not installed on this cluster, so `! NBO`/`! NPA` are inert here) |
| 5.8 | Excited States via MCRPA (rule G's Rydberg-acceptor probe) |

Section numbers in the filenames are read back from each page's own top
heading rather than hardcoded, so an ORCA renumbering shows up in the
filename instead of silently making the label wrong. The fetcher also
deletes any same-version file it did not just write, so a renumbered chapter
does not leave a stale duplicate behind.

Each file starts with a `<<<SOURCE url>>>` line, marks every heading with
`<<<SECTION n.n.n>>>`, and fences input examples between `<<<INPUT>>>` and
`<<<END INPUT>>>` — so a grep hit can be cited by section number, and the
input examples (210 across these six chapters) can be located directly.
Regenerate or add a chapter by editing `CHAPTERS` in:

```
python code/orca_manual_fetch.py
```

The manual host serves a valid certificate but omits its intermediate, so a
plain fetch fails with "unable to get local issuer certificate". The script
repairs this by fetching the intermediate named in the leaf's AIA extension
and retrying — verification stays on throughout; it is never disabled.

## Coverage

Every keyword `templates/orca_casscf.inp.j2` can emit is grounded in these
chapters (47 of 47 at last check). Adding a chapter is one line in
`CHAPTERS` in `code/orca_manual_fetch.py`.

This is still a subset of the manual, chosen to cover what this project
actually emits — not geometry optimisation, frequencies, solvation, or the
single-reference correlation methods. A keyword from outside these chapters
is a `needs_review`, not a guess.

## Copyright

These chapters are **copyrighted by FACCTs GmbH and the ORCA developers** and
are not ours to redistribute. They are committed here only because this
repository is **private**, which makes this a personal working copy rather
than publication.

**If this repository is ever made public, these files must be removed from
the working tree *and* rewritten out of git history first** — deleting them
in a later commit is not enough, since the blobs remain reachable in every
earlier commit. `.gitignore` carries the same warning.
