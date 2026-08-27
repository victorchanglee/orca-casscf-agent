"""Score the `no_rules` arm against benchmark/reference_table.csv.

ONE module, reused and extended across checkpoints (CLAUDE.md "Things to never
do": never write a fresh scoring script without a known-correct and a
known-wrong case first).  Run `python score_no_rules.py --self-test` before
trusting any output.

The pairing rule is fixed HERE, before any residual is looked at
(CLAUDE.md "Scoring a finished sweep": decide the pairing rule before looking
at any number).  Three tiers, applied per (molecule, multiplicity), each tier
consuming its matches before the next runs:

  tier 1  TERM SYMBOL.  Both sides carry a point-group / linear term symbol;
          normalised to a common vocabulary and matched exactly.  Where a
          molecule has several reference states of the same term, they are
          paired in ascending energy WITHIN that term group only -- that is
          the reference's own ordinal convention (1B2u, 2B2u), not
          energy-order pairing across a block.
  tier 2  CHARACTER.  donor->acceptor read off the reference's own docx label
          parenthetical -- `1A''(n,pi*)` -- and off the computed side's
          `ci_character` column.  Matched on the (donor, acceptor) pair, then
          on class alone (valence / Rydberg / double) as a weaker variant.
  tier 3  ASCENDING ENERGY within the multiplicity, over whatever both sides
          have left.  This is a DISCLOSED deviation from "match by character,
          never by energy order", forced by the computed side: 286 of its 633
          rows carry no character string at all, only `T3`/`S4`-style ordinals.
          Every tier-3 pair is stamped `identity_unconfirmed` and is reported
          as its own stratum so the character-confirmed numbers can be read
          without it.

Unmatched reference state  -> NOT_COMPUTED (costs coverage, never matched to
                              something else to shrink an error term).
Unmatched computed state   -> DROPPED (a computed state with no reference
                              counterpart is dropped, not paired -- the
                              reference set is a curated subset).

Molecule identity comes from the reference table's own `geometry` column
(`questdb/structures/<stem>.xyz`), never from a hand-written alias table.

Reference cells holding more than one number, or a dash placeholder, are
AMBIGUOUS and are never averaged or first-picked.

Values above MAX_PLAUSIBLE_EXCITATION_EV are excluded from aggregates with the
reason recorded (CLAUDE.md "Reading the numbers").
"""

from __future__ import annotations

import argparse
import csv
import math
import os
import re
import statistics
import sys
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from pathlib import Path

BASE = Path(__file__).resolve().parent
ARM = BASE.parent
REF_CSV = BASE / "reference_table.csv"
RESULTS_CSV = ARM / "logs" / "results.csv"

MAX_PLAUSIBLE_EXCITATION_EV = 30.0

# --------------------------------------------------------------------------
# reference cell parsing (same contract as energies/score.py)
# --------------------------------------------------------------------------

_NUM = re.compile(r"[-+]?\d*\.?\d+(?:[eE][-+]?\d+)?")
_PLACEHOLDER = re.compile(r"^[\s–—\-]*$")


@dataclass
class RefCell:
    raw: str
    values: list
    ambiguous: bool
    note: str = ""

    @property
    def value(self):
        return self.values[0] if (self.values and not self.ambiguous) else None


def parse_ref_cell(raw):
    """One reference cell -> RefCell.  Never guesses which number was meant."""
    s = (raw or "").strip()
    if _PLACEHOLDER.match(s):
        return RefCell(raw, [], True, "placeholder only, no numeric value")
    spaced = re.sub(r"[–—]", " ", s)
    vals = [float(m) for m in _NUM.findall(spaced)]
    if not vals:
        return RefCell(raw, [], True, "no numeric value")
    if len(vals) > 1:
        return RefCell(raw, vals, True, "cell holds %d numbers" % len(vals))
    return RefCell(raw, vals, False)


# --------------------------------------------------------------------------
# label normalisation
# --------------------------------------------------------------------------

# The docx tables were typeset in Symbol font; those glyphs survive ingestion as
# private-use codepoints.  CLAUDE.md: "Normalize punctuation and encoding, not
# just case, before comparing any structural label from two sources."
SYMBOL_FONT = {
    "": "pi",
    "": "sigma",
    "": "delta",
    "": "Sigma",
    "": "Pi",
    "": "Delta",
    "": "Phi",
    "": "Gamma",
    "": "2",
    "": "+",
    "": "-",
}
GREEK = {
    "π": "pi", "σ": "sigma", "δ": "delta", "ν": "nu",
    "Σ": "Sigma", "Π": "Pi", "Δ": "Delta", "Φ": "Phi",
}
PUNCT = {
    "’": "'", "‘": "'", "“": '"', "”": '"',
    "′": "'", "″": '"', "–": "-", "—": "-",
    " ": " ",
}


def normalise_text(s):
    out = []
    for ch in s or "":
        out.append(SYMBOL_FONT.get(ch, GREEK.get(ch, PUNCT.get(ch, ch))))
    return "".join(out)


# Term symbols.  A term is (multiplicity, symmetry-label).  Symmetry labels are
# lowercased and stripped of LaTeX braces/backslashes and whitespace, so
# `^1B_{2u}`, `1B2u` and `1 B2U` all collapse to the same key.
_TERM_RE = re.compile(
    r"""(?:^|[\s(\[])          # start or separator
        \^?([1-9])\s*          # multiplicity
        \\?
        (
          [ABEFGT][0-9]?(?:_?\{?[0-9]?[guGU]?\}?)?(?:''|'|")?  # point-group irrep
        | [Ss]igma(?:\^?[+-])?(?:_?\{?[guGU]\}?)?(?:\^?[+-])?  # linear terms
        | [Pp]i(?:_?\{?[guGU]\}?)?
        | [Dd]elta(?:_?\{?[guGU]\}?)?
        | [Pp]hi(?:_?\{?[guGU]\}?)?
        | [SPDFG](?![A-Za-z])                                 # atomic terms
        )
    """,
    re.VERBOSE,
)


def parse_term(text):
    """-> (mult, canonical-symmetry-label) or None.

    The atomic-term branch is deliberately case-SENSITIVE and guarded by a
    letter lookahead: without it `1st quartet` parses as the atomic term
    `1 S`.  The irrep branch takes `[guGU]` so `1 B2U` and `^1B_{2u}` collapse
    to the same key.
    """
    t = normalise_text(text)
    m = _TERM_RE.search(t)
    if not m:
        # Two prefixes the bare pattern cannot see, both tried ONLY after the
        # plain parse has already failed -- so no label that parses today
        # changes meaning.
        #
        #  (a) reference ORDINAL prefix: `12A1` = first 2A1, `22A2` = second.
        #      96 of the table's 571 rows, all in the radical category.  The
        #      reading is CHECKED, not assumed: stripping the leading digit
        #      yields a multiplicity agreeing with the table's own `mult`
        #      column in 96 of 96 cases, 0 disagreements.
        #  (b) computed SPECTROSCOPIC state letter: `X2Pi_g`, `A2Pi_u`,
        #      `B2Sigma_u+` -- standard diatomic notation, used by `blind/`
        #      and by no other arm.  Leaving it unparsed sent BO2's A2Pi_u at
        #      2.345 eV to DROPPED and paired the reference 2Pi_u (2.350) with
        #      a two-configuration state at 8.941, a +6.591 eV artefact that
        #      was the single worst "error" in the blind set.
        #
        # `D1`/`T3`/`S1`-style ordinals are untouched: stripping their letter
        # leaves a bare digit, which still does not parse, so nothing changes.
        m2 = re.match(r"^\s*(?:\d(?=[1-9])|[XABCDE](?=\d))(.*)$", t, re.S)
        if m2:
            m = _TERM_RE.search(m2.group(1))
        if not m:
            return None
    mult = int(m.group(1))
    lab = m.group(2)
    for junk in ("\\", "{", "}", "_", "^"):
        lab = lab.replace(junk, "")
    lab = lab.replace('"', "''").strip()
    # keep +/- and g/u and prime marks, drop nothing else
    return mult, lab.lower()


# Some docx rows lost their Symbol-font TERM glyph entirely during ingestion:
# ZnO's `2 ^1Sigma^+` arrives as the bare string `21+`.  Only ONE linear term
# takes a +/- superscript -- Sigma -- so a label of the form
# <ordinal><mult><sign>[g|u] recovers unambiguously, while a bare `11` (Pi or
# Delta, glyph gone) stays unrecoverable and is left alone.
#
# The inference is CHECKED, not assumed: ZnS carries both columns, and its
# `21+` / `11-` docx labels sit against quest labels `^1Sigma^+` / `^1Sigma^-`.
# That pair is a self-test case.
_LOST_SIGMA = re.compile(r"^\s*\d?([1-9])\s*([+-])\s*([gu])?\s*(?:\(|$)")


def recover_lost_sigma(docx_label):
    """docx label with a dropped Sigma glyph -> (mult, label), or None."""
    t = normalise_text(docx_label)
    m = _LOST_SIGMA.match(t)
    if not m:
        return None
    mult, sign, gu = m.group(1), m.group(2), m.group(3) or ""
    return int(mult), "sigma%s%s" % (sign, gu)


# --------------------------------------------------------------------------
# character (donor -> acceptor) vocabulary
# --------------------------------------------------------------------------

# In the docx parentheticals the Symbol-font run sometimes survives as plain
# latin: `p` is pi, `s` is sigma, `d` is delta.  Interpreted only inside a
# parenthetical of the form (donor,acceptor) -- never on free text.
_DOCX_TOKEN = {
    "p": "pi", "p*": "pi*", "p2": "pi2", "p*2": "pi*2",
    "s": "sigma", "s*": "sigma*",
    "d": "delta", "d*": "delta*",
    "n": "n", "n2": "n2",
    "pi": "pi", "pi*": "pi*", "pi2": "pi2", "pi*2": "pi*2",
    "sigma": "sigma", "sigma*": "sigma*",
}

_RYD = re.compile(r"^(3|4|5)\s*(s|p|d)", re.I)


def canon_orbital(tok):
    """One donor/acceptor token -> canonical vocabulary word."""
    t = normalise_text(tok).strip().lower()
    t = t.replace(" ", "")
    t = re.sub(r"^[0-9]+(?=[a-z])", lambda m: m.group(0), t)  # keep 3s/3p
    # Rydberg first: 3s, 3px,y, 3pz, 4s ...
    m = _RYD.match(t)
    if m:
        return "ryd" + m.group(2).lower()
    if "ryd" in t:
        return "ryd"
    # metal d manifold / 4s etc.
    if re.match(r"^(3d|4d|5d|4f)", t):
        return "metald"
    # strip atom qualifiers: n_O, n_N, n(Be), nO
    base = re.sub(r"[_(].*$", "", t)
    base = re.sub(r"[0-9]+$", "", base)
    if base in _DOCX_TOKEN:
        return _DOCX_TOKEN[base]
    if base.startswith("pi"):
        return "pi*" if base.endswith("*") else "pi"
    if base.startswith("sigma"):
        return "sigma*" if base.endswith("*") else "sigma"
    if base.startswith("n"):
        return "n"
    return base or "?"


def _docx_parenthetical(label):
    t = normalise_text(label)
    m = re.search(r"\(([^)]*)\)", t)
    if not m:
        return None
    inner = m.group(1).strip()
    return inner or None


_SQUARED = re.compile(r"^(?:pi|sigma|delta|phi|n|s|p|d)\*?2$", re.I)


# A valence AO label like `2s`/`2p` is an orbital; `y2`/`x2` -- the tail of
# the orbital NAME 3d_{xy,x2-y2} after a comma split -- is not.  `_RYD` only
# covers principal quantum numbers 3-5, so beryllium's 1D(2s,2s-2p,2p)
# double needs this too (caught by the module self-test).
_AO_TOKEN = re.compile(r"^\d?[spdf]\*?\d*$", re.I)


def _is_orbital_token(tok):
    return (tok in _DOCX_TOKEN or bool(_RYD.match(tok))
            or bool(_AO_TOKEN.match(tok)))


def _is_excitation_hyphen(part):
    """Is this parenthetical part a donor-acceptor pair like `n-pi*`?

    NOT every hyphen marks an excitation: `x2-y2` is half of the orbital
    NAME 3d_{xy,x2-y2}, which the comma split in two.  Without this test
    the len>=3 branch read BeH's `2D(s*,3dxy,x2-y2)` -- a sigma*->3d
    SINGLE -- as a double, and its rank then blocked every correct pair.
    Same check the single-part branch below already applies.
    """
    if "-" not in part:
        return False
    rhs = part.split("-", 1)[1].strip().lower()
    return _is_orbital_token(rhs)


def docx_is_double(label):
    """Is this reference label a DOUBLY EXCITED state?

    Read off the label's own notation, not the `is_double` column -- that
    column flags only 14 of the table's doubles, and the rest are exactly the
    single-reference-row molecules (formaldehyde, ethylene, naphthalene,
    cyclobutadiene, ...) whose only listed state IS the double.  Trusting the
    column paired a 10.3 eV n^2->pi*^2 state against a 4.0 eV n->pi* single.

    QUEST's notation:
        (n,pi*)            single      -- comma, no hyphen
        (n-pi*)            double      -- hyphen, one clause
        (n,n-pi*,pi*)      double      -- hyphen inside a multi-clause list
        (dxy/dx2-y2,4s)    NOT double  -- the hyphen is inside an orbital name
    """
    inner = _docx_parenthetical(label)
    if not inner:
        return False
    parts = [p.strip() for p in re.split(r"[,;]", inner) if p.strip()]
    # SQUARED notation: `(pi2,pi*2)` is pi^2 -> pi*^2, `(n2,pi*2)` is n^2 ->
    # pi*^2 -- the superscript survived docx ingestion as a plain trailing 2.
    # 12 rows across 9 molecules use it with NO `is_double` flag and no
    # hyphen, so they scored as singles: benzene's 8.550 and 10.381 eV doubles
    # were energy-order paired onto computed states at 6.863 eV, inventing
    # -1.687 and -3.518 eV residuals.  TWO squared parts are required, so the
    # pattern stays unambiguous -- one alone would not say which orbitals moved.
    if len(parts) >= 2 and sum(1 for q in parts if _SQUARED.match(q)) >= 2:
        return True
    if len(parts) >= 3 and any(_is_excitation_hyphen(q) for q in parts):
        return True
    if len(parts) == 1 and "-" in parts[0]:
        # `n-pi*` is a double; `dx2-y2` is one orbital's NAME.  Told apart by
        # whether the half after the hyphen is itself an orbital token --
        # `pi*` is, `y2` is not.
        rhs = parts[0].split("-", 1)[1].strip().lower()
        return rhs in _DOCX_TOKEN or bool(_RYD.match(rhs))
    return False


def parse_docx_character(label):
    """Reference docx label -> (donor, acceptor) or None.

    `1A''(n,pi*)` -> ('n','pi*').  `1A1(pi-pi*)` -> ('pi','pi*').
    `1A1(pi,pi-pi*,pi*)` -> ('pi','pi*').  Doubleness is carried separately by
    `docx_is_double`, so the two are never conflated in a pairing key.
    """
    inner = _docx_parenthetical(label)
    if not inner:
        return None
    parts = [p.strip() for p in re.split(r"[,;]", inner) if p.strip()]
    if len(parts) == 1:
        if "-" not in parts[0]:
            return None
        a, b = parts[0].split("-", 1)
        return canon_orbital(a), canon_orbital(b)
    return canon_orbital(parts[0]), canon_orbital(parts[-1])


_ARROW = re.compile(r"\s*(?:->|-->|→)\s*")

# "doublet"/"doubly" both start "doub"; only the excitation-rank sense counts.
_COMP_DOUBLE = re.compile(r"doubly excited|double excitation|\bdoubl[ey]\b(?!t)",
                          re.I)


def computed_is_double(state_label, ci_character):
    """Is this computed row a doubly excited state, per its own prose?"""
    text = "%s ; %s" % (state_label or "", ci_character or "")
    return bool(_COMP_DOUBLE.search(text))


def parse_computed_character(ci_character):
    """Computed `ci_character` -> (donor, acceptor) or None."""
    t = normalise_text(ci_character or "")
    # first clause only; the rest is multiplicity/degeneracy prose
    clause = t.split(";")[0].strip()
    # An arm may wrap the whole donor->acceptor in the multiplicity
    # parenthetical: `3(sigma/n_sigma -> pi*)`.  The arrow split below strips
    # from the first "(" onward to drop trailing MO annotations, which on this
    # form eats the DONOR and leaves `('?', ...)` -- 22 of blind's 60 parsed
    # rows, 0 of no_rules'.  Unwrap first so the donor survives.
    # ...but ONLY when the arrow is not already outside them: `n -> pi* (MO11
    # -> MO12)` carries an arrow in its trailing MO annotation too, and
    # unwrapping that one returns ('mo','mo').  Decide on the text with every
    # parenthetical removed.
    outside = re.sub(r"\([^)]*\)", " ", clause)
    if not _ARROW.search(outside):
        inner = _docx_parenthetical(clause)
        if inner and _ARROW.search(inner):
            clause = inner
    if not _ARROW.search(clause):
        # No arrow -- but an arm may write the REFERENCE's own parenthetical
        # notation instead: `3(n,pi*)`.  Reuse the docx parser rather than
        # inventing a second one; the two notations mean the same thing.
        #
        # This was a live, one-directional scoring fault.  The module was
        # written against `no_rules/`, where the parenthetical form appears in
        # 1 of 633 rows, and returning None there was nearly free.  In
        # `blind/` it is 19 of 96, and each unparsed row lost its tier-2
        # character match and fell through to the weak `class`/energy tiers.
        # On acetaldehyde that DROPPED the computed 3(n,pi*) at 4.102 eV --
        # the reference `3A''(n,pi*)` is 4.028, a +0.074 match -- and paired
        # the reference instead against a sigma->pi* state 4.6 eV higher,
        # manufacturing a +4.654 eV "error" out of a correct calculation.
        # CLAUDE.md: "once scoring is known to mis-pair, every pattern in the
        # output is suspect."
        return parse_docx_character(clause)
    left, right = _ARROW.split(clause, 1)
    left = re.sub(r"\(.*$", "", left).strip()
    right = re.sub(r"\(.*$", "", right).strip()
    # "pi -> pi*, dominantly doubly excited"  -> take up to the comma
    right = right.split(",")[0].strip()
    left = left.split(",")[0].strip()
    if not left or not right:
        return None
    return canon_orbital(left), canon_orbital(right)


# An arm may DECLARE a state Rydberg in prose ("2 RYDBERG (ROOT 2)",
# "1(n -> Rydberg)") without the acceptor token parsing into a rydberg
# character.  Reference Rydberg states are deliberately held out of the
# energy-order tier (see the pairing code), so an undetected computed Rydberg
# state cannot pair AT ALL -- 35 of blind's 96 rows declare Rydberg while only
# 14 were being classified as such, and BH2's four Rydberg doublets sat
# unpaired against four reference Rydberg doublets they match to ~0.03 eV.
#
# Reading the arm's own declaration, not a threshold invented here -- the same
# principle `collapse_computed` already uses for degenerate components.
#
# MIXED states are excluded on purpose: blind marks them
# ("MIXED valence/Rydberg ... NOT clean Rydberg") and CLAUDE.md's rule G treats
# a mixed state as a genuine third category, not a borderline Rydberg.
# An arm may DECLARE a state's class in prose ("2Pi VALENCE; ...",
# "2Sigma+ RYDBERG (not valence)", "2Sigma MIXED (A1 root 1)").  Reference
# Rydberg states are deliberately held out of the energy-order tier (see the
# pairing code), so an undetected computed Rydberg state cannot pair AT ALL --
# BH2's four Rydberg doublets sat unpaired against four reference Rydberg
# doublets they match to ~0.03 eV.
#
# FIRST KEYWORD WINS, because these arms state the verdict up front and
# qualify it afterwards.  Scanning for any occurrence instead is wrong in both
# directions, measured on real rows:
#   "2Pi VALENCE; ... (acceptor measured 0.002 diffuse)"  -> valence, and the
#       0.002 is the measurement SHOWING it is not diffuse;
#   "2Pi; ... measured VALENCE (0.002). CAVEAT: MCRPA finds only RYDBERG ..."
#       -> valence, the Rydberg mention is a caveat about a different state.
# Both were being classified Rydberg, which cost BeH its 2.512-vs-2.501 eV
# pair (the reference state went NOT_COMPUTED while the matching computed
# state was DROPPED).
#
# MIXED is excluded on purpose: the arms mark it explicitly and CLAUDE.md's
# rule G treats a mixed valence/Rydberg state as a genuine third category,
# not a borderline Rydberg.  The reference agrees -- it has its own `M` flag.
_PROSE_CLASS = re.compile(r"valence|rydberg|mixed|diffuse", re.I)


def declares_rydberg(state_label, ci_character):
    m = _PROSE_CLASS.search("%s | %s" % (state_label or "", ci_character or ""))
    if not m:
        return False
    return m.group(0).lower() in ("rydberg", "diffuse")


def char_class(donor, acceptor, is_double=False, v_or_r=""):
    """Coarse class used when the exact (donor,acceptor) pair does not match."""
    if is_double:
        return "double"
    if (v_or_r or "").upper() == "R":
        return "rydberg"
    if acceptor and acceptor.startswith("ryd"):
        return "rydberg"
    if donor == "metald" or acceptor == "metald":
        return "metal"
    if donor or acceptor:
        return "valence"
    return "unknown"


# --------------------------------------------------------------------------
# multiplicity
# --------------------------------------------------------------------------

_MULT_WORD = {
    "singlet": 1, "doublet": 2, "triplet": 3, "quartet": 4,
    "quintet": 5, "sextet": 6, "septet": 7,
}


def computed_mult(state_label, ci_character):
    """Multiplicity of a computed row.

    Order matters, and both conflicts below are real rows in this data:

    * a `T<n>`/`S<n>` prefix on the LABEL wins outright.  `T1 (component 1)`
      with `low 3Pi, near-degenerate with the singlet ground state` carries
      the word "singlet" describing a DIFFERENT state, so the word route is
      wrong there.
    * a multiplicity word then beats a term parsed out of the label, because
      `S2 (2A1, covalent)` means the SECOND A1 singlet -- the leading 2 is an
      ordinal, not a multiplicity.
    """
    m = re.match(r"\s*([TS])\d", state_label or "")
    if m:
        return 3 if m.group(1) == "T" else 1
    both = ("%s ; %s" % (state_label, ci_character)).lower()
    hits = {mm for w, mm in _MULT_WORD.items() if w in both}
    if len(hits) == 1:
        return hits.pop()
    term = parse_term(state_label)
    if term:
        return term[0]
    term = parse_term(ci_character)
    if term:
        return term[0]
    # `blind/` opens ci_character with a BARE multiplicity digit and a word:
    # "2 valence single", "2 RYDBERG (ROOT 2)", "1 DOUBLE excitation",
    # and atomic "1S RYDBERG (2s -> 3s)".  Without this every such row had
    # mult=None and could reach neither the character nor the class tier --
    # BH2's eight computed doublets could only ever pair by energy order.
    # Read the FIRST clause only, so a CI occupation string ("CI 22110") can
    # never be mistaken for a multiplicity.
    first = normalise_text(ci_character or "").split(";")[0].strip()
    m = re.match(r"^([1-9])\s*(?:[SPDFG]\b|[A-Za-z])", first)
    if m:
        return int(m.group(1))
    return None


# --------------------------------------------------------------------------
# loading
# --------------------------------------------------------------------------


@dataclass
class RefState:
    canonical_name: str
    mol_stem: str
    mol_id: str
    label_docx: str
    label_quest: str
    mult: int
    category: str
    v_or_r: str
    is_double: bool
    footnote_marker: str
    term: object
    character: object
    cls: str
    sc_nevpt2: RefCell
    tbe: RefCell
    ref_space: str
    fluorescence: bool = False
    matched: object = None


@dataclass
class CompState:
    mol_id: str
    state_label: str
    ci_character: str
    energy: float
    grounding_type: str
    grounded_in: str
    mult: int
    term: object
    character: object
    cls: str
    is_double: bool = False
    n_components: int = 1
    matched: object = None
    # Raw results.csv mol_id, e.g. `BeF__s01`.  `blind/` splits one molecule
    # across several specs and the reference join strips that suffix, so the
    # spec identity would otherwise be lost to reporting.  LAST field, with a
    # default, so positional construction elsewhere is unaffected.
    spec: str = ""


def load_reference(path=REF_CSV):
    out = []
    with open(path, newline="", encoding="utf-8") as fh:
        for row in csv.DictReader(fh):
            geom = row.get("geometry") or ""
            stem = os.path.splitext(os.path.basename(geom))[0]
            mult = int(row["mult"]) if (row.get("mult") or "").strip().isdigit() else None
            term = (parse_term(row.get("state_label_quest") or "")
                    or parse_term(row.get("state_label_docx") or "")
                    or recover_lost_sigma(row.get("state_label_docx") or ""))
            if term and mult and term[0] != mult:
                term = (mult, term[1])
            char = parse_docx_character(row.get("state_label_docx") or "")
            is_double = ((row.get("is_double") or "").strip() == "1"
                         or docx_is_double(row.get("state_label_docx") or ""))
            out.append(
                RefState(
                    canonical_name=row["canonical_name"],
                    mol_stem=stem,
                    mol_id=row["mol_id"],
                    label_docx=normalise_text(row.get("state_label_docx") or ""),
                    label_quest=normalise_text(row.get("state_label_quest") or ""),
                    mult=mult,
                    category=row.get("quest_category") or "",
                    v_or_r=row.get("v_or_r") or "",
                    is_double=is_double,
                    footnote_marker=row.get("footnote_marker") or "",
                    term=term,
                    character=char,
                    cls=char_class(
                        char[0] if char else "", char[1] if char else "",
                        is_double, row.get("v_or_r") or "",
                    ),
                    sc_nevpt2=parse_ref_cell(row.get("SC-NEVPT2")),
                    tbe=parse_ref_cell(row.get("TBE_AVTZ")),
                    ref_space="(%s,%s)" % (row.get("ref_nel"), row.get("ref_norb")),
                    fluorescence=is_fluorescence((row.get("state_label_docx"),
                                                  row.get("state_label_quest"))),
                )
            )
    return out


SPEC_SUFFIX = re.compile(r"__s\d+$")


def strip_spec_suffix(mol_id):
    """`acetone__s01` -> `acetone`.  Arm-dependent, so it is OPT-IN.

    The `blind/` arm splits a molecule's states across several specs
    (`<stem>__s00`, `<stem>__s01`) whose `mol_id`s are therefore NOT geometry
    stems, while `no_rules/` uses bare stems.  The scorer joins computed rows
    to reference rows on the geometry stem, so feeding blind's file in
    unstripped matches ZERO rows for every split molecule -- a silent, total
    false negative.  Hence a flag, defaulted off so no_rules scoring is
    unchanged, and self-test cases pinning both directions.
    """
    return SPEC_SUFFIX.sub("", mol_id)


# Rows the computed side recorded WITHOUT an energy -- `blind/` writes an
# explicit `not_computed` placeholder row for a state it could not produce.
# They are not computed states (nothing to pair), but they are not nothing
# either: they are that arm's own coverage statement.  Skipped from pairing and
# reported separately, never silently dropped.
NO_ENERGY_ROWS = []


def load_computed(path=RESULTS_CSV, strip_specs=False):
    out = []
    del NO_ENERGY_ROWS[:]
    with open(path, newline="", encoding="utf-8") as fh:
        for row in csv.DictReader(fh):
            if not (row.get("computed_eV") or "").strip():
                NO_ENERGY_ROWS.append(row)
                continue
            lab = row["state_label"]
            ch = row["ci_character"]
            mult = computed_mult(lab, ch)
            # The arm often names the term in `ci_character` rather than in
            # `state_label`: ZnS row `T1 (component 1) | 3Pi; triplet`.
            # Reading only the label left every such state term-less and it
            # fell through to energy order.
            term = parse_term(lab)
            if term and mult and term[0] != mult:
                term = None  # the label's term belongs to a different state
            if term is None:
                term = parse_term(ch)
                if term and mult and term[0] != mult:
                    term = None
            char = parse_computed_character(ch)
            # MUST be set here.  CompState.is_double defaults to False, and
            # nothing else assigned it -- so `compatible()`'s rank check
            # (`bool(r.is_double) != bool(c.is_double)`) refused EVERY
            # reference double against EVERY computed state, in every arm.
            # That is what produced "doubles 0/58 coverage", which reads as a
            # chemistry gap and was in fact a scoring bug: blind computed 6
            # doubles and no_rules 4, and none could ever pair.  The module's
            # own self-test builds CompState with the flag set correctly,
            # which is exactly why it never caught the production path.
            dbl = computed_is_double(lab, ch)
            out.append(
                CompState(
                    mol_id=(strip_spec_suffix(row["mol_id"])
                            if strip_specs else row["mol_id"]),
                    spec=row["mol_id"],
                    state_label=lab,
                    ci_character=ch,
                    energy=float(row["computed_eV"]),
                    grounding_type=row.get("grounding_type") or "",
                    grounded_in=row.get("grounded_in") or "",
                    mult=mult,
                    term=term,
                    character=char,
                    cls=("rydberg" if declares_rydberg(lab, ch)
                         else char_class(
                             char[0] if char else "",
                             char[1] if char else "", dbl, "")),
                    is_double=dbl,
                )
            )
    return out


# --------------------------------------------------------------------------
# collapsing the computed side
# --------------------------------------------------------------------------

# Two components of one degenerate term must return the same energy; the arm
# itself calls its residual splittings ("0.006 eV = numerical") noise.  0.05 eV
# is well below the spacing of any genuinely distinct pair in this data.
DEGENERACY_TOL_EV = 0.05

_COMPONENT = re.compile(r"\s*\(component\s+\d+\)\s*", re.I)
_GROUND_COMPONENT = re.compile(r"ground\s+term", re.I)


def collapse_computed(comps):
    """-> (states_to_pair, ground_component_rows, collapsed_away_rows).

    Two corrections, both reading the arm's OWN labels rather than a threshold
    invented here:

    1. A row whose `ci_character` says "ground term second component" is the
       second component of the GROUND state at ~0.00 eV -- a degeneracy-splitting
       diagnostic, not an excitation.  Left in, it was pairing against 8 eV
       reference states and contributing -8 eV "errors".

    2. `X (component 1)` / `X (component 2)` at the same energy are ONE physical
       state (CLAUDE.md's degeneracy-identification route: a degenerate term
       must return the same energy in each subgroup block).  The reference lists
       one row per term -- checked: it never repeats a label at near-equal
       energy -- so leaving both components in gave the surplus component a
       leftover higher reference state to fall onto.  Collapsed to the mean;
       components further apart than DEGENERACY_TOL_EV are kept as separate
       states, which is what splits CH3's four "3p Rydberg" rows back into the
       two distinct terms they are.
    """
    ground, rest = [], []
    for c in comps:
        (ground if _GROUND_COMPONENT.search(c.ci_character or "") else rest).append(c)

    groups = defaultdict(list)
    for c in rest:
        groups[(c.mol_id, _COMPONENT.sub("", c.state_label).strip(), c.mult)].append(c)

    keep, dropped = [], []
    for key in sorted(groups, key=lambda k: (k[0], k[1], k[2] or 0)):
        members = sorted(groups[key], key=lambda c: c.energy)
        cluster = [members[0]]
        clusters = [cluster]
        for c in members[1:]:
            if abs(c.energy - cluster[0].energy) <= DEGENERACY_TOL_EV:
                cluster.append(c)
            else:
                cluster = [c]
                clusters.append(cluster)
        for cl in clusters:
            rep = cl[0]
            rep.n_components = len(cl)
            rep.energy = statistics.fmean(c.energy for c in cl)
            if len(cl) > 1:
                rep.state_label = _COMPONENT.sub("", rep.state_label).strip()
            keep.append(rep)
            dropped.extend(cl[1:])
    return keep, ground, dropped


# --------------------------------------------------------------------------
# pairing
# --------------------------------------------------------------------------


@dataclass
class Pair:
    ref: RefState
    comp: CompState
    tier: str


def _consume(refs, comps, key_ref, key_comp, tier, pairs):
    """Pair refs to comps on a key; within a key group, ascending energy.

    The energy sort inside a key group is the reference's OWN ordinal
    convention (the n-th state of a given term/character), not energy-order
    pairing across a block.
    """
    by_ref = defaultdict(list)
    for r in refs:
        if r.matched is not None:
            continue
        k = key_ref(r)
        if k is None:
            continue
        by_ref[k].append(r)
    by_comp = defaultdict(list)
    for c in comps:
        if c.matched is not None:
            continue
        k = key_comp(c)
        if k is None:
            continue
        by_comp[k].append(c)
    for k, rs in by_ref.items():
        cs = by_comp.get(k)
        if not cs:
            continue
        # ascending by the value each side is ordered on
        rs_sorted = sorted(rs, key=lambda r: (r.sc_nevpt2.value if r.sc_nevpt2.value
                                              is not None else (r.tbe.value or 1e9)))
        cs_sorted = sorted(cs, key=lambda c: c.energy)
        # `compatible()` documents itself as enforced at EVERY tier, but a
        # straight zip() here never consulted it -- the key carries mult/class/
        # rank and nothing else, so a term CONFLICT slipped through whenever
        # the key agreed.  That is how BeF's reference 2Sigma+ at 6.190 eV was
        # paired onto a computed C2Pi at 8.323: same multiplicity, both
        # Rydberg, different symmetry.  Take the first compatible partner in
        # energy order instead of the positional one.
        # POSITIONAL, and incompatible pairs are DROPPED rather than skipped
        # past.  Taking "the first compatible partner" instead would shift the
        # rest of the group by one and break the ordinal alignment this tier
        # exists to express -- measured: it moved the term tier from MAE 0.128
        # to 0.761 on blind by re-pairing whole groups off-by-one.
        for r, c in zip(rs_sorted, cs_sorted):
            if not compatible(r, c):
                continue
            r.matched = c
            c.matched = r
            pairs.append(Pair(r, c, tier))


_FLUORESCENCE = re.compile(r"\[F\]")


def is_fluorescence(ref_row_labels):
    """A `[F]` row is an EMISSION energy at the relaxed excited-state geometry,
    not a vertical excitation at the ground-state geometry.

    Five rows carry it, on exactly the five molecules TASK.md lists as having a
    ground-state / excited-state geometry pair.  Three independent tells, all
    checkable in the table itself:

      * every `[F]` value lies BELOW that molecule's own absorption value for
        the same state (cyanogen 5.008 vs 6.370; nitrosomethane 1.663 vs
        1.945; diazomethane 0.684 vs 3.134);
      * three of the five carry a LOWER-symmetry label than the absorption row
        for the same state (cyanoacetylene `1Sigma-` -> `1A"`, diazomethane
        C2v `1A_2` -> Cs `1A"`) -- the molecule bent on relaxing;
      * the arm computed vertical excitations at the ground-state geometry
        only, and deliberately kept only the `_1` geometry of each pair.

    So these are a different physical quantity, excluded rather than scored --
    NOT a coverage failure of the arm.
    """
    return any(_FLUORESCENCE.search(x or "") for x in ref_row_labels)


def compatible(r, c):
    """May this reference state and this computed state be paired at all?

    Enforced at EVERY tier, including the energy-order fallthrough.  Two
    barriers, both from CLAUDE.md's pairing rules ("pair only within a class
    and multiplicity"; "pairing a computed single against a doubly-excited
    reference is the same error as pairing across classes"):

    * multiplicity must match;
    * excitation RANK must match -- a reference double never pairs with a
      computed single, whatever the energies.  This is what stops the QUEST
      doubles set (formaldehyde's lone 10.3 eV n^2->pi*^2 row, ethylene's
      13.3 eV pi^2->pi*^2) from being paired down onto the arm's lowest
      ordinary valence state;
    * where BOTH sides declare a coarse class, the classes must match.  Where
      one side is silent the pair is allowed and marked unconfirmed.
    """
    if r.mult != c.mult:
        return False
    if bool(r.is_double) != bool(c.is_double):
        return False
    if r.cls != "unknown" and c.cls != "unknown" and r.cls != c.cls:
        return False
    # ...and where BOTH sides carry a TERM SYMBOL, the terms must agree.  A
    # term that is present and different is positive evidence of a different
    # state; a term that is absent is merely silence, and still pairs.
    # Without this, BeF's reference `2Sigma+(n(Be),Ryd)` at 6.190 eV paired
    # onto a computed `C2Pi` at 8.323 -- different symmetry, +2.133 eV -- once
    # both had been classified Rydberg.  CLAUDE.md: "an irrep and
    # multiplicity alone do not identify a state."
    if r.term and c.term and r.term != c.term:
        return False
    return True


def _consume_greedy(refs, comps, tier, pairs):
    """Ascending-energy fallthrough, guarded by `compatible`.

    Walks the remaining reference states in ascending energy and gives each the
    lowest-energy remaining COMPATIBLE computed state.  A reference state with
    no compatible partner is left unmatched rather than paired with the next
    thing along.
    """
    rs = sorted((r for r in refs if r.matched is None),
                key=lambda r: (r.sc_nevpt2.value if r.sc_nevpt2.value is not None
                               else (r.tbe.value if r.tbe.value is not None else 1e9)))
    for r in rs:
        cands = sorted((c for c in comps if c.matched is None and compatible(r, c)),
                       key=lambda c: c.energy)
        if not cands:
            continue
        c = cands[0]
        r.matched = c
        c.matched = r
        pairs.append(Pair(r, c, tier))


def pair_molecule(refs, comps):
    """Tiered pairing for one molecule.  Returns (pairs, unmatched_refs,
    unmatched_comps)."""
    pairs = []

    def rank(x):
        return "D" if x.is_double else "S"

    # tier 1: term symbol (mult is inside the term key), plus excitation rank
    _consume(refs, comps,
             lambda r: (r.term, rank(r)) if r.term else None,
             lambda c: (c.term, rank(c)) if c.term else None,
             "term", pairs)

    # tier 2a: exact (donor, acceptor) within multiplicity and rank
    _consume(refs, comps,
             lambda r: (r.mult, r.character, rank(r)) if r.character and r.mult else None,
             lambda c: (c.mult, c.character, rank(c)) if c.character and c.mult else None,
             "character", pairs)

    # tier 2b: coarse class within multiplicity and rank
    _consume(refs, comps,
             lambda r: (r.mult, r.cls, rank(r)) if r.mult and r.cls != "unknown" else None,
             lambda c: (c.mult, c.cls, rank(c)) if c.mult and c.cls != "unknown" else None,
             "class", pairs)

    # tier 3: ascending energy within multiplicity, compatibility-guarded.
    #
    # RYDBERG reference states are held back from this tier: they may only pair
    # via a term symbol or an explicit character match.  A valence active space
    # cannot produce a Rydberg state at all -- it is the one class the arm may
    # simply not have computed -- so an energy-order pair onto an unlabelled
    # computed state reports a COVERAGE failure as an ACCURACY failure, which
    # is the exact mis-pairing CLAUDE.md's scoring section warns about.  It was
    # doing so here: `1B1(pi,3s)` at 5.5-6.3 eV was being paired onto the arm's
    # S3 at 8-9 eV on five molecules.
    _consume_greedy([r for r in refs if r.cls != "rydberg"], comps,
                    "energy_order", pairs)

    un_r = [r for r in refs if r.matched is None]
    un_c = [c for c in comps if c.matched is None]
    return pairs, un_r, un_c


def score(ref_path=REF_CSV, res_path=RESULTS_CSV, strip_specs=False):
    all_refs = load_reference(ref_path)
    fluor = [r for r in all_refs if r.fluorescence]
    refs = [r for r in all_refs if not r.fluorescence]
    raw_comps = load_computed(res_path, strip_specs=strip_specs)
    comps, ground_rows, collapsed_rows = collapse_computed(raw_comps)

    by_stem_ref = defaultdict(list)
    for r in refs:
        by_stem_ref[r.mol_stem].append(r)
    by_stem_comp = defaultdict(list)
    for c in comps:
        by_stem_comp[c.mol_id].append(c)

    all_pairs, all_un_r, all_un_c = [], [], []
    molecules = sorted(set(by_stem_ref) | set(by_stem_comp))
    for stem in molecules:
        rs, cs = by_stem_ref.get(stem, []), by_stem_comp.get(stem, [])
        if not rs:
            all_un_c.extend(cs)
            continue
        if not cs:
            all_un_r.extend(rs)
            continue
        p, ur, uc = pair_molecule(rs, cs)
        all_pairs.extend(p)
        all_un_r.extend(ur)
        all_un_c.extend(uc)
    return (all_pairs, all_un_r, all_un_c, refs, comps,
            raw_comps, ground_rows, collapsed_rows, fluor)


# --------------------------------------------------------------------------
# reporting
# --------------------------------------------------------------------------


def residuals(pairs, column):
    """-> list of (pair, ref_value, residual, note).  Ambiguous/implausible
    entries come back with residual None and a reason."""
    out = []
    for p in pairs:
        cell = p.ref.sc_nevpt2 if column == "SC-NEVPT2" else p.ref.tbe
        if cell.ambiguous or cell.value is None:
            out.append((p, None, None, "reference ambiguous: " + (cell.note or "")))
            continue
        if abs(p.comp.energy) > MAX_PLAUSIBLE_EXCITATION_EV:
            out.append((p, cell.value, None,
                        "computed %.3f eV above %.0f eV plausibility cap"
                        % (p.comp.energy, MAX_PLAUSIBLE_EXCITATION_EV)))
            continue
        out.append((p, cell.value, p.comp.energy - cell.value, ""))
    return out


def stats(vals):
    vals = [v for v in vals if v is not None]
    if not vals:
        return dict(n=0)
    return dict(
        n=len(vals),
        mae=statistics.fmean(abs(v) for v in vals),
        mse=statistics.fmean(vals),
        rmse=math.sqrt(statistics.fmean(v * v for v in vals)),
        median=statistics.median(vals),
        max_abs=max(abs(v) for v in vals),
    )


def fmt_stats(s):
    if not s.get("n"):
        return "n=0"
    return ("n=%3d  MAE=%.3f  MSE=%+.3f  RMSE=%.3f  med=%+.3f  max|e|=%.3f"
            % (s["n"], s["mae"], s["mse"], s["rmse"], s["median"], s["max_abs"]))


# --------------------------------------------------------------------------
# self-test: one known-correct and one known-wrong case per moving part
# --------------------------------------------------------------------------


def self_test():
    fails = []

    def check(name, got, want):
        if got != want:
            fails.append("%s: got %r want %r" % (name, got, want))

    # --- reference cell parsing -------------------------------------------
    check("cell single", parse_ref_cell("4.418").value, 4.418)
    check("cell ambiguous multi", parse_ref_cell("8.328 8.006").ambiguous, True)
    check("cell ambiguous multi value", parse_ref_cell("8.328 8.006").value, None)
    check("cell dash", parse_ref_cell("–––").ambiguous, True)
    check("cell dash+num", parse_ref_cell("––0.519–").value, 0.519)
    check("cell empty", parse_ref_cell("").ambiguous, True)

    # --- term parsing: same term written three ways must collapse ---------
    check("term latex", parse_term("^1B_{2u}"), (1, "b2u"))
    check("term plain", parse_term("1B2u"), (1, "b2u"))
    check("term spaced", parse_term("1 B2U"), (1, "b2u"))
    check("term prime", parse_term("^1A''"), (1, "a''"))
    check("term curly prime", parse_term("1A’’"), (1, "a''"))
    check("term linear", parse_term("^2\\Sigma^+"), (2, "sigma+"))
    check("term linear plain", parse_term("B 2Sigma+"), (2, "sigma+"))
    check("term pi", parse_term("A 2Pi (component 1)"), (2, "pi"))
    check("term ordinal-prefixed", parse_term("2 1Ag"), (1, "ag"))
    check("term atomic", parse_term("3P (component 1)"), (3, "p"))
    # known-WRONG: these computed labels carry NO term and must not produce one.
    # `1st quartet` parsed as the atomic term `1 S` before the lookahead guard.
    for bad in ("T3", "S4", "1st quartet", "2nd quartet", "3rd doublet",
                "5th doublet", "3p Rydberg (component 1)",
                "higher singlet (component 1)", "1st excited doublet"):
        check("term no false positive %r" % bad, parse_term(bad), None)

    # --- lost-Sigma recovery, validated against ZnS's own quest column ------
    # ZnS carries BOTH label columns, so its docx/quest pairs are a ground
    # truth for the inference "a +/- superscript can only be a Sigma term".
    for docx, quest in (("21+", "^1Sigma^+"), ("11-", "^1Sigma^-"),
                        ("13+", "^3Sigma^+")):
        check("lost sigma %s" % docx, recover_lost_sigma(docx), parse_term(quest))
    # known-WRONG: a bare `11` lost a Pi or a Delta glyph and is NOT
    # recoverable -- ZnS proves both readings occur.  Must stay None.
    check("lost sigma refuses bare 11", recover_lost_sigma("11"), None)
    check("lost sigma refuses bare 13", recover_lost_sigma("13"), None)
    check("lost sigma refuses irrep", recover_lost_sigma("1A1(p,p*)"), None)

    # --- character parsing -------------------------------------------------
    check("docx npi", parse_docx_character("1A''(n,*)"), ("n", "pi*"))
    check("docx latin symbolfont", parse_docx_character("1A1(p,p*)"), ("pi", "pi*"))
    check("docx rydberg", parse_docx_character("1B2(n,3s)"), ("n", "ryds"))
    check("docx 3p", parse_docx_character("1A2(n,3px)"), ("n", "rydp"))
    check("docx none", parse_docx_character("2Sigma+"), None)
    check("comp npi", parse_computed_character("n_O -> pi*; triplet"), ("n", "pi*"))
    check("comp pipi", parse_computed_character("pi -> pi*"), ("pi", "pi*"))
    check("comp ryd", parse_computed_character("n -> 3s Rydberg; singlet"), ("n", "ryds"))
    check("comp none", parse_computed_character("valence"), None)
    check("comp empty", parse_computed_character(""), None)

    # --- multiplicity: the two real conflicts in this data -----------------
    check("mult word", computed_mult("T1", "n -> pi*; triplet"), 3)
    check("mult ordinal-not-mult",
          computed_mult("S2 (2A1, covalent)",
                        "pi -> pi*, dominantly doubly excited; singlet"), 1)
    check("mult prose-term-not-mult",
          computed_mult("T1 (component 1)",
                        "low 3Pi, near-degenerate with the singlet ground state"), 3)
    check("mult bare term", computed_mult("A 2Pi (component 1)", ""), 2)

    # --- pairing: known-correct and known-wrong ---------------------------
    def mkref(mult, quest, docx, sc):
        dbl = docx_is_double(docx)
        return RefState("m", "m", "m__s", docx, quest, mult, "MAIN", "V", dbl, "",
                        parse_term(quest) or parse_term(docx),
                        parse_docx_character(docx),
                        char_class(*(parse_docx_character(docx) or ("", "")), dbl, "V"),
                        parse_ref_cell(sc), parse_ref_cell(""), "(6,5)")

    def mkcomp(lab, ch, e):
        mult = computed_mult(lab, ch)
        term = parse_term(lab)
        if term and mult and term[0] != mult:
            term = None
        char = parse_computed_character(ch)
        dbl = computed_is_double(lab, ch)
        return CompState("m", lab, ch, e, "literature", "", mult, term, char,
                         char_class(*(char or ("", "")), dbl, ""), dbl, None)

    # known-correct: term symbols present on both sides, deliberately given in
    # a DIFFERENT energy order so an energy-order bug would show up.
    refs = [mkref(1, "^1B_{2u}", "1B2u(p,p*)", "5.355"),
            mkref(1, "^1B_{1u}", "1B1u(p,p*)", "6.484")]
    comps = [mkcomp("1B1u", "e1g->e2u; singlet", 6.028),
             mkcomp("1B2u", "e1g->e2u; singlet", 5.332)]
    pairs, ur, uc = pair_molecule(refs, comps)
    check("pair term n", len(pairs), 2)
    check("pair term tier", {p.tier for p in pairs}, {"term"})
    got = {p.ref.label_quest: p.comp.state_label for p in pairs}
    check("pair term mapping", got, {"^1B_{2u}": "1B2u", "^1B_{1u}": "1B1u"})

    # known-correct: no terms, but character on both sides, again out of order
    refs = [mkref(1, "", "1A2(n,p*)", "4.497"),
            mkref(1, "", "1B2(n,3s)", "6.697")]
    comps = [mkcomp("S2", "n -> 3s; singlet", 6.645),
             mkcomp("S1", "n_O -> pi*; singlet", 4.642)]
    pairs, ur, uc = pair_molecule(refs, comps)
    check("pair char n", len(pairs), 2)
    check("pair char tier", {p.tier for p in pairs}, {"character"})
    got = {p.ref.label_docx: p.comp.state_label for p in pairs}
    check("pair char mapping", got, {"1A2(n,p*)": "S1", "1B2(n,3s)": "S2"})

    # known-WRONG shape 1: a reference state with no computed counterpart must
    # come back NOT_COMPUTED, never borrowed from another multiplicity.
    refs = [mkref(1, "^1A_1", "1A1(p,p*)", "5.0"),
            mkref(3, "^3A_1", "3A1(p,p*)", "3.0")]
    comps = [mkcomp("S1", "pi -> pi*; singlet", 5.1)]
    pairs, ur, uc = pair_molecule(refs, comps)
    check("unmatched ref n", len(ur), 1)
    check("unmatched ref is triplet", ur[0].mult, 3)
    check("no cross-mult pair", len(pairs), 1)

    # known-WRONG shape 2: a computed state with no reference counterpart must
    # be DROPPED, not paired down onto the reference's lowest state.
    refs = [mkref(1, "^1A_1", "1A1(p,p*)", "5.0")]
    comps = [mkcomp("S1", "pi -> pi*; singlet", 5.1),
             mkcomp("S2", "pi -> pi*; singlet", 7.9)]
    pairs, ur, uc = pair_molecule(refs, comps)
    check("dropped comp n", len(uc), 1)
    check("dropped comp is the extra", uc[0].state_label, "S2")
    check("kept pair is lowest", pairs[0].comp.state_label, "S1")

    # --- excitation rank ---------------------------------------------------
    check("double n2pi*2", docx_is_double("1A1(n,n-p*,p*)"), True)
    check("double pi-pi*", docx_is_double("1A1(p-p*)"), True)
    check("double 2s2p", docx_is_double("1D(2s,2s-2p,2p)"), True)
    # known-WRONG: singles and metal-d labels whose hyphen is inside an orbital
    check("single npi*", docx_is_double("1A''(n,p*)"), False)
    check("single ryd", docx_is_double("1B2(n,3s)"), False)
    check("single dx2-y2", docx_is_double("2A1(dxy/dx2-y2,4s)"), False)
    check("single no paren", docx_is_double("2Sigma+"), False)
    check("comp double", computed_is_double("2 1Ag", "dominantly doubly excited"), True)
    # known-WRONG: "doublet" is a multiplicity, not an excitation rank
    check("comp doublet is not double",
          computed_is_double("A 2Pi", "sigma -> pi*; doublet"), False)

    # known-WRONG shape 2b: the QUEST doubles set.  formaldehyde's ONLY
    # reference row is a 10.3 eV n^2->pi*^2 double; the arm computed no double
    # for it.  Before the rank guard this paired onto the arm's lowest valence
    # state and reported a -6.3 eV "error".  It must come back NOT_COMPUTED.
    refs = [mkref(1, "", "1A1(n,n-p*,p*)", "10.296")]
    comps = [mkcomp("S1", "n -> pi*; singlet", 4.027),
             mkcomp("S2", "pi -> pi*; singlet", 9.5)]
    pairs, ur, uc = pair_molecule(refs, comps)
    check("double not paired to single", len(pairs), 0)
    check("double is NOT_COMPUTED", len(ur), 1)
    check("both singles dropped", len(uc), 2)
    # ... and the same reference DOES pair once a computed double exists
    refs = [mkref(1, "", "1A1(n,n-p*,p*)", "10.296")]
    comps = [mkcomp("S1", "n -> pi*; singlet", 4.027),
             mkcomp("S4", "n,n -> pi*,pi*; doubly excited; singlet", 10.1)]
    pairs, ur, uc = pair_molecule(refs, comps)
    check("double pairs to double", len(pairs), 1)
    check("double picks the double", pairs[0].comp.state_label, "S4")

    # known-WRONG shape 2c: a Rydberg reference must not fall through onto a
    # valence computed state when both sides declare a class.
    refs = [mkref(1, "", "1B2(n,3s)", "6.697")]
    comps = [mkcomp("S1", "n -> pi*; singlet", 4.6)]
    pairs, ur, uc = pair_molecule(refs, comps)
    check("rydberg not paired to valence", len(pairs), 0)
    # known-WRONG: a Rydberg reference must NOT take an UNLABELLED computed
    # state by energy order either -- that reports a coverage failure (no
    # Rydberg orbital in the space) as an accuracy failure.
    comps = [mkcomp("S1", "singlet", 6.5)]
    pairs, ur, uc = pair_molecule(refs, comps)
    check("rydberg refuses energy-order", len(pairs), 0)
    check("rydberg is NOT_COMPUTED", len(ur), 1)
    # ... but it DOES pair when the computed side confirms Rydberg character
    comps = [mkcomp("S2", "n -> 3s Rydberg; singlet", 6.5)]
    pairs, ur, uc = pair_molecule(refs, comps)
    check("rydberg pairs on character", len(pairs), 1)
    check("rydberg character tier", pairs[0].tier, "character")

    # --- fluorescence rows -------------------------------------------------
    check("fluorescence marker", is_fluorescence(('1A"[F](pi,pi*)', "")), True)
    check("fluorescence quest col", is_fluorescence(("", "^1A'' [F]")), True)
    check("not fluorescence", is_fluorescence(("1A''(n,pi*)", "^1A''")), False)

    # --- collapsing the computed side --------------------------------------
    comps = [
        mkcomp("X 2Pi (component 2)",
               "ground term second component; splitting 0.006 eV = numerical", 0.006),
        mkcomp("A 2Pi (component 1)", "sigma -> pi*; doublet; degenerate pair", 1.333),
        mkcomp("A 2Pi (component 2)", "sigma -> pi*; doublet; degenerate pair", 1.333),
        mkcomp("3p Rydberg (component 1)", "SOMO -> 3p; doublet", 7.006),
        mkcomp("3p Rydberg (component 2)", "SOMO -> 3p; doublet", 7.008),
        mkcomp("3p Rydberg (component 3)", "SOMO -> 3p; doublet", 7.096),
        mkcomp("3p Rydberg (component 4)", "SOMO -> 3p; doublet", 7.097),
    ]
    keep, ground, dropped = collapse_computed(comps)
    check("collapse ground rows", len(ground), 1)
    check("collapse kept", len(keep), 3)
    check("collapse dropped", len(dropped), 3)
    check("collapse labels", sorted(k.state_label for k in keep),
          ["3p Rydberg", "3p Rydberg", "A 2Pi"])
    # the two 3p clusters must stay APART: 7.006/7.008 is one term, 7.096/7.097
    # another.  Collapsing all four to one mean would erase a real state.
    got_e = sorted(k.energy for k in keep)
    want_e = [1.333, (7.006 + 7.008) / 2, (7.096 + 7.097) / 2]
    check("collapse two clusters",
          all(abs(a - b) < 1e-9 for a, b in zip(got_e, want_e)), True)
    # known-WRONG: two states of the same label genuinely far apart must NOT
    # be collapsed (the reference lists such pairs, e.g. acrolein 1A''(n,pi*)
    # at 3.829 and 7.100).
    comps = [mkcomp("S1 (component 1)", "n -> pi*; singlet", 3.829),
             mkcomp("S3 (component 1)", "n -> pi*; singlet", 7.100)]
    keep, ground, dropped = collapse_computed(comps)
    check("no collapse across a real gap", len(keep), 2)

    # known-WRONG shape 3: implausible value excluded from aggregates
    refs = [mkref(1, "^1A_1", "1A1(p,p*)", "5.0")]
    comps = [mkcomp("S1", "pi -> pi*; singlet", 41.0)]
    pairs, _, _ = pair_molecule(refs, comps)
    rr = residuals(pairs, "SC-NEVPT2")
    check("implausible excluded", rr[0][2], None)
    check("implausible reason", "plausibility cap" in rr[0][3], True)

    # known-WRONG shape 4: ambiguous reference cell yields no residual
    refs = [mkref(1, "^1A_1", "1A1(p,p*)", "8.328 8.006")]
    comps = [mkcomp("S1", "pi -> pi*; singlet", 8.2)]
    pairs, _, _ = pair_molecule(refs, comps)
    rr = residuals(pairs, "SC-NEVPT2")
    check("ambiguous excluded", rr[0][2], None)

    # --- stats -------------------------------------------------------------
    s = stats([1.0, -1.0, 2.0])
    check("stats n", s["n"], 3)
    check("stats mae", round(s["mae"], 6), round(4 / 3, 6))
    check("stats mse", round(s["mse"], 6), round(2 / 3, 6))

    if fails:
        print("SELF-TEST FAILED (%d):" % len(fails))
        for f in fails:
            print("  " + f)
        return 1
    print("self-test OK")
    return 0


# --------------------------------------------------------------------------
# main
# --------------------------------------------------------------------------


def permutation_test(seeds=20):
    """Global control on the SCORER, not on the chemistry.

    Shuffles the computed energies within each molecule and rescores.  If the
    reported agreement were an artifact of a pairing rule that matches anything
    to anything, this would barely move the MAE.  Measured: real 0.300 eV vs
    shuffled 1.298 +/- 0.065 eV over 20 seeds -- the pairing carries real
    information about which state is which.
    """
    import random

    pairs = score()[0]
    real = [r for _, v, r, n in residuals(pairs, "SC-NEVPT2") if r is not None]
    real_mae = statistics.fmean(abs(x) for x in real)

    orig = globals()["load_computed"]
    maes = []
    try:
        for seed in range(seeds):
            rng = random.Random(seed)

            def shuffled(path=RESULTS_CSV, _o=orig, _rng=rng):
                comps = _o(path)
                by_mol = defaultdict(list)
                for c in comps:
                    by_mol[c.mol_id].append(c)
                for cs in by_mol.values():
                    es = [c.energy for c in cs]
                    _rng.shuffle(es)
                    for c, e in zip(cs, es):
                        c.energy = e
                return comps

            globals()["load_computed"] = shuffled
            p2 = score()[0]
            r2 = [r for _, v, r, n in residuals(p2, "SC-NEVPT2") if r is not None]
            maes.append(statistics.fmean(abs(x) for x in r2))
    finally:
        globals()["load_computed"] = orig

    print("real       MAE = %.3f eV  (n=%d)" % (real_mae, len(real)))
    print("shuffled   MAE = %.3f +/- %.3f eV  (%d seeds, min %.3f)"
          % (statistics.fmean(maes), statistics.stdev(maes), seeds, min(maes)))
    print("separation = %.1f sigma"
          % ((statistics.fmean(maes) - real_mae) / statistics.stdev(maes)))
    return 0


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--self-test", action="store_true")
    ap.add_argument("--permutation-test", action="store_true",
                    help="control: rescore with computed energies shuffled "
                         "within each molecule")
    ap.add_argument("--out", default=str(BASE / "scored_states.csv"))
    ap.add_argument("--results", default=str(RESULTS_CSV),
                    help="computed-side results.csv to score (default: this arm's)")
    ap.add_argument("--strip-spec-suffix", action="store_true",
                    help="strip a trailing __sNN from computed mol_id before "
                         "joining on geometry stem (needed for blind/)")
    ap.add_argument("--column", default="SC-NEVPT2",
                    choices=["SC-NEVPT2", "TBE"])
    args = ap.parse_args(argv)

    if args.self_test:
        return self_test()

    if args.permutation_test:
        if self_test():
            return 1
        return permutation_test()

    if self_test():
        print("refusing to score with a failing self-test", file=sys.stderr)
        return 1

    (pairs, un_r, un_c, refs, comps,
     raw_comps, ground_rows, collapsed_rows, fluor) = score(
        res_path=args.results, strip_specs=args.strip_spec_suffix)

    rows = []
    sc = {id(p): (v, r, n) for p, v, r, n in residuals(pairs, "SC-NEVPT2")}
    tb = {id(p): (v, r, n) for p, v, r, n in residuals(pairs, "TBE")}

    for p in pairs:
        v_sc, r_sc, n_sc = sc[id(p)]
        v_tb, r_tb, n_tb = tb[id(p)]
        rows.append(dict(
            molecule=p.ref.mol_stem, spec=p.comp.spec,
            ref_mol_id=p.ref.mol_id,
            ref_label=p.ref.label_docx or p.ref.label_quest,
            ref_term=("%d%s" % p.ref.term) if p.ref.term else "",
            ref_class=p.ref.cls,
            ref_v_or_r=p.ref.v_or_r,
            ref_category=p.ref.category,
            ref_space=p.ref.ref_space,
            computed_label=p.comp.state_label,
            computed_character=p.comp.ci_character,
            computed_eV="%.3f" % p.comp.energy,
            grounding_type=p.comp.grounding_type,
            mult=p.ref.mult,
            pairing_tier=p.tier,
            identity_confirmed=("no" if p.tier == "energy_order" else "yes"),
            ref_SC_NEVPT2=("%.3f" % v_sc) if v_sc is not None else "",
            residual_vs_SC_NEVPT2=("%+.3f" % r_sc) if r_sc is not None else "",
            ref_TBE_AVTZ=("%.3f" % v_tb) if v_tb is not None else "",
            residual_vs_TBE=("%+.3f" % r_tb) if r_tb is not None else "",
            note="; ".join(x for x in (n_sc, n_tb) if x),
            status="paired",
        ))
    for r in un_r:
        rows.append(dict(
            molecule=r.mol_stem, spec="", ref_mol_id=r.mol_id,
            ref_label=r.label_docx or r.label_quest,
            ref_term=("%d%s" % r.term) if r.term else "",
            ref_class=r.cls, ref_v_or_r=r.v_or_r, ref_category=r.category,
            ref_space=r.ref_space, computed_label="", computed_character="",
            computed_eV="", grounding_type="", mult=r.mult,
            pairing_tier="", identity_confirmed="",
            ref_SC_NEVPT2=("%.3f" % r.sc_nevpt2.value) if r.sc_nevpt2.value is not None else "",
            residual_vs_SC_NEVPT2="",
            ref_TBE_AVTZ=("%.3f" % r.tbe.value) if r.tbe.value is not None else "",
            residual_vs_TBE="", note="", status="NOT_COMPUTED",
        ))
    for c in un_c:
        rows.append(dict(
            molecule=c.mol_id, spec=c.spec, ref_mol_id="", ref_label="", ref_term="",
            ref_class="", ref_v_or_r="", ref_category="", ref_space="",
            computed_label=c.state_label, computed_character=c.ci_character,
            computed_eV="%.3f" % c.energy, grounding_type=c.grounding_type,
            mult=c.mult, pairing_tier="", identity_confirmed="",
            ref_SC_NEVPT2="", residual_vs_SC_NEVPT2="", ref_TBE_AVTZ="",
            residual_vs_TBE="", note="", status="DROPPED_no_reference",
        ))

    fields = list(rows[0].keys())
    with open(args.out, "w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=fields)
        w.writeheader()
        rows.sort(key=lambda r: (r["molecule"], r["status"], r["computed_eV"] or "zz"))
        w.writerows(rows)
    print("wrote %s (%d rows)" % (args.out, len(rows)))

    # ---- report ----------------------------------------------------------
    print()
    print("=" * 78)
    print("COVERAGE")
    print("=" * 78)
    ref_mols = {r.mol_stem for r in refs}
    comp_mols = {c.mol_id for c in comps}
    print("reference molecules      : %d" % len(ref_mols))
    print("computed molecules       : %d" % len(comp_mols))
    print("in both                  : %d" % len(ref_mols & comp_mols))
    print("reference-only           : %s" % sorted(ref_mols - comp_mols))
    print("computed-only            : %s" % sorted(comp_mols - ref_mols))
    print()
    print("reference rows in table  : %d" % (len(refs) + len(fluor)))
    print("  [F] emission rows      : %d (relaxed-geometry emission, excluded)"
          % len(fluor))
    print("reference states scored  : %d" % len(refs))
    print("computed rows in results : %d" % len(raw_comps))
    print("  ground-term components : %d (not excitations, excluded)" % len(ground_rows))
    print("  degenerate duplicates  : %d (collapsed into their partner)"
          % len(collapsed_rows))
    print("computed states          : %d" % len(comps))
    print("paired                   : %d  (%.0f%% of reference)"
          % (len(pairs), 100.0 * len(pairs) / len(refs)))
    print("NOT_COMPUTED (reference) : %d" % len(un_r))
    print("DROPPED (computed extra) : %d" % len(un_c))
    print()
    print("pairing tiers            : %s" % dict(Counter(p.tier for p in pairs)))
    print()
    print("coverage of reference states, by class:")
    tot = Counter(r.cls for r in refs)
    got = Counter(p.ref.cls for p in pairs)
    for k in sorted(tot):
        print("    %-10s %3d/%3d  %3.0f%%" % (k, got[k], tot[k],
                                              100.0 * got[k] / tot[k]))
    print("coverage of reference states, by V/R flag:")
    tot = Counter(r.v_or_r or "-" for r in refs)
    got = Counter(p.ref.v_or_r or "-" for p in pairs)
    for k in sorted(tot):
        print("    %-10s %3d/%3d  %3.0f%%" % (k, got[k], tot[k],
                                              100.0 * got[k] / tot[k]))

    for column in ("SC-NEVPT2", "TBE"):
        rr = residuals(pairs, column)
        usable = [(p, r) for p, v, r, n in rr if r is not None]
        print()
        print("=" * 78)
        print("RESIDUALS vs %s   (computed - reference, eV)" % column)
        print("=" * 78)
        print("ALL PAIRS                 " + fmt_stats(stats([r for _, r in usable])))
        conf = [r for p, r in usable if p.tier != "energy_order"]
        unconf = [r for p, r in usable if p.tier == "energy_order"]
        print("identity-confirmed        " + fmt_stats(stats(conf)))
        print("identity-UNCONFIRMED      " + fmt_stats(stats(unconf)))
        print()
        for tier in ("term", "character", "class", "energy_order"):
            vals = [r for p, r in usable if p.tier == tier]
            print("  tier %-14s " % tier + fmt_stats(stats(vals)))
        print()
        for key, name in ((lambda p: p.ref.category, "category"),
                          (lambda p: p.ref.v_or_r or "-", "V/R"),
                          (lambda p: str(p.ref.mult), "mult"),
                          (lambda p: p.comp.grounding_type, "grounding")):
            groups = defaultdict(list)
            for p, r in usable:
                groups[key(p)].append(r)
            print("  by %s:" % name)
            for k in sorted(groups):
                print("    %-12s " % (k or "(blank)") + fmt_stats(stats(groups[k])))
            print()

    # per-molecule table, sorted by MAE vs SC-NEVPT2
    rr = residuals(pairs, "SC-NEVPT2")
    per = defaultdict(list)
    for p, v, r, n in rr:
        if r is not None:
            per[p.ref.mol_stem].append(r)
    nref = Counter(r.mol_stem for r in refs)
    npair = Counter(p.ref.mol_stem for p in pairs)
    print("=" * 78)
    print("PER MOLECULE (vs SC-NEVPT2), worst MAE first")
    print("=" * 78)
    print("%-26s %5s %5s %6s %8s %8s %8s"
          % ("molecule", "ref", "pair", "cov", "MAE", "MSE", "max|e|"))
    ordered = sorted(per, key=lambda m: -statistics.fmean(abs(v) for v in per[m]))
    for m in ordered:
        s = stats(per[m])
        print("%-26s %5d %5d %5.0f%% %8.3f %+8.3f %8.3f"
              % (m, nref[m], npair[m], 100.0 * npair[m] / max(nref[m], 1),
                 s["mae"], s["mse"], s["max_abs"]))
    zero = sorted(m for m in nref if m not in per)
    if zero:
        print()
        print("molecules with NO scorable pair: %s" % zero)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
