# Geometry integrity screen — `questdb/structures/`

The geometry is a **control** in this replication: copied verbatim, never
optimised. So a bad coordinate is invisible to everything downstream — the SCF
converges, the CASSCF converges, the excitation energy looks plausible, and the
number is simply wrong for a different molecule. Nothing in the escalation
ladder reads coordinates.

`qtools/check_geometries.py` screens all 197 files. It carries a known-good
(acetone) and a known-bad (allyl) case, and **the known-bad case is what made
it usable**: the first version, a nearest-neighbour-vs-covalent-radius test,
reported all 197 clean *including* allyl, whose C–H bonds run from 0.94 to
1.48 Å. Without the known-bad fixture I would have believed it.

9 files flagged; each adjudicated by hand below. **4 are real, 5 are the
screen's own false positives.**

## Real — 3 files are in BOHR, not ÅNGSTRÖM

ORCA's `* xyzfile` reads Ångström. Multiplying by 1.8897 puts every bond in
these three into the normal range, and lands each within ~2% of its known
equilibrium bond length — which is what a CCSD(T) optimisation should give:

| file | as shipped | × 1.8897 | literature *r*ₑ |
| --- | --- | --- | --- |
| `ScO.xyz` | Sc–O 0.899 Å | 1.699 Å | ≈1.666 Å |
| `ScS.xyz` | Sc–S 1.147 Å | 2.168 Å | ≈2.135 Å |
| `CON.xyz` | C–O 0.626, N–O 0.708 Å | 1.183, 1.338 Å | plausible for this radical |

As shipped these are physically impossible (no Sc–O bond is 0.9 Å; the sum of
covalent radii alone is 2.36 Å). **Do not submit these three verbatim.** When
those molecules come up, convert explicitly and record the conversion in the
verdict as a declared deviation from the shipped file — the unit
interpretation is unambiguous, but it is still a change to a control and has
to be visible.

## Real — `allyl.xyz` is corrupt

```
C-H nearest-neighbour distances: 0.940, 0.940, 1.078, 1.078, 1.081, 1.082, 1.082, 1.475 Å
C-C: C0-C1 1.248, C0-C2 1.382 Å
```

A C–H of 0.940 Å and another of 1.475 Å are both impossible, and allyl's two
C–C bonds must be equal by symmetry.

**Diagnosed, not guessed.** The defect is the **sign of atom 1's
z-coordinate** (`C 0.0 1.22229951 0.19729492`, second atom in the file). With
`z = −0.19729492`:

| | as shipped | with the sign corrected |
| --- | --- | --- |
| C0–C1 / C0–C2 | 1.248 / 1.382 Å | **1.3818 / 1.3818 Å** |
| C–H | 0.940 … 1.475 Å | **1.0783, 1.0783, 1.0807, 1.0807, 1.0822** |
| point group | Cs | **C2v** |

Every bond length becomes canonical for the allyl radical and the molecule
becomes C2v — which is what the published table requires, since allyl's tuples
are in `a1,b1,b2,a2`. The competing hypothesis (flip atom 2's z instead) was
tested and rejected: it gives two C–C bonds of 1.248 Å, far too short, and a
C–H of 0.940 Å remains.

**This is why all 8 allyl specs failed the batch pre-check.** ORCA
auto-detected Cs and reported RMS displacement 0.000000 au — the symmetry
handling was working perfectly on the geometry it was given. The published
C2v irreps were simply unreachable.

**Status: `needs_review`.** Reconstructing a coordinate is a change to input
data, not a chemistry decision, so it is flagged rather than applied.

## False positives — 5 files, all genuine bond-order differences

The equivalent-bond check compares nearest-neighbour distances within one
element pair. It cannot know that a molecule contains two different bond
*orders* of the same pair:

| file | flagged | why it is fine |
| --- | --- | --- |
| `aminobenzonitrile.xyz` | C–N 1.163 vs 1.366 | nitrile C≡N vs amine C–N |
| `dimethylaminobenzonitrile_1.xyz` | C–N 1.162 vs 1.363 | same |
| `dimethylaminobenzonitrile_2.xyz` | C–N 1.161 vs 1.407 | same |
| `tolan.xyz` | C–C 1.213 vs 1.399 | alkyne C≡C vs aromatic C–C |
| `TiN.xyz` | Ti–N at 69% of covalent sum | genuine triple bond; *r*ₑ ≈ 1.58 Å, file has 1.599 Å — correct |

**The threshold was deliberately not loosened to remove these.** The real
corruption sits at 57% spread and the false positives at 15–21%, so a cutoff
between them would separate this particular set — but that is fitting to the
data in hand. The screen stays sensitive and its output is adjudicated by
hand; it is a screen, not a verdict.

## Consequences for the sweep

- `allyl` (8 specs) — blocked, `needs_review`.
- `ScO`, `ScS`, `CON` — convert to Ångström at submission, record as a
  declared deviation.
- `TiN`, `aminobenzonitrile`, `dimethylaminobenzonitrile_1/_2`, `tolan` —
  clear, proceed normally.
- All other 188 geometries pass.
