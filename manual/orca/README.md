# ORCA manual chapters

Reference chapters used by the agent to verify keyword syntax before putting
an option in an input file (see the "ORCA manual" section of `../../CLAUDE.md`).

`text/` is what the agent greps. It now has two kinds of file, from two
sources.

## HTML-sourced (current, preferred)

Fetched from the ORCA 6.1 manual at `orca-manual.mpi-muelheim.mpg.de`:

| chapter | file stem |
| --- | --- |
| 3.13 Complete and Incomplete Active Space SCF (CASSCF and RAS/ORMAS) | `3.13 CASSCF and RAS-ORMAS (ORCA 6.1)` |
| 3.14 Iterative Configuration Expansion CI (ICE-CI) | `3.14 ICE-CI (ORCA 6.1)` |
| 3.15 Density Matrix Renormalization Group (DMRG) | `3.15 DMRG (ORCA 6.1)` |
| 3.16 N-Electron Valence State Perturbation Theory (NEVPT2) | `3.16 NEVPT2 (ORCA 6.1)` |
| 3.17 Complete Active Space Perturbation Theory (CASPT2, CASPT2-K) | `3.17 CASPT2 (ORCA 6.1)` |
| 3.18 CAS-DFT | `3.18 CASDFT (ORCA 6.1)` |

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

## PDF-sourced (legacy)

The four PDFs in this directory predate the HTML mirror. Only
`7.15 ... ORCA 6.0` still has an extracted `text/` counterpart: it is a
different manual version (6.0) with no HTML equivalent fetched. The 3.13,
3.15 and 3.16 extractions were removed once the HTML versions landed —
identical keyword coverage, but the PDF extraction interleaved ~540 lines of
site navigation chrome into the text, which polluted every grep. The PDFs
themselves are kept for reading page context around a hit, and
`code/orca_manual_extract.py` (needs `pypdf`) regenerates their text if a
page-numbered citation is ever needed again.

## Coverage gap

These chapters cover the CASSCF/post-CASSCF methods, not the whole manual.
`templates/orca_casscf.inp.j2` emits four things that are **not** grounded
here — the `cc-pVTZ-DK` basis, `SlowConv`, `DEFGRID2` and `xyzfile` — which
live in the basis-set, SCF-convergence, grid and input-format chapters.
They are trusted on the strength of converged production runs, not the
manual. Add those chapters to `CHAPTERS` in `code/orca_manual_fetch.py` to
close the gap.

## Copyright

These chapters are **copyrighted by FACCTs GmbH and the ORCA developers** and
are not ours to redistribute. They are committed here only because this
repository is **private**, which makes this a personal working copy rather
than publication.

**If this repository is ever made public, these files must be removed from
the working tree *and* rewritten out of git history first** — deleting them
in a later commit is not enough, since the blobs remain reachable in every
earlier commit. `.gitignore` carries the same warning.
