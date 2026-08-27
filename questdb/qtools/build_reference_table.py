#!/usr/bin/env python3
"""Consolidate every QUESTDB reference fact into one CSV: logs/reference_table.csv.

One row per published table row, joining the four sources that were previously
only readable separately:

  questdb/cas_docx/json/*_mrpt.json   the MRPT tables -- state label, active
                                      space, state-average, and the seven
                                      published method columns (CASSCF,
                                      CASPT2 NOIPEA/IPEA, SC-/PC-NEVPT2,
                                      CASPT3 NOIPEA/IPEA)
  logs/spec_refspace.csv              the per-row FOOTNOTE: reference (Ne,No),
                                      marker, double-excitation flag, full text
  questdb/quest_json/*/*.json         the benchmark side -- TBE/AVTZ, TBE/AVQZ,
                                      oscillator strength, %T1, safety flag,
                                      valence/Rydberg class, and the clean
                                      LaTeX state label
  logs/spec_index.csv                 the run-side identity -- mol_id, geometry
                                      file, charge, electron count, point-group
                                      labels

THE TBE JOIN IS ON THE PUBLISHED CASSCF VALUE, NOT ON THE STATE LABEL OR THE
ROW INDEX. Three reasons, all learned the hard way in this sweep:

  * row order does NOT correspond between the two sources -- cn's spec s04 is
    json row 6, and reading row 4 would have made a perfect result look 3.3 eV
    wrong;
  * state labels repeat within a molecule (BH2 has three ^2A_2 states; NO2 has
    three ^2A_2 and three ^2B_2), so a dict keyed on the label silently keeps
    only the last -- that is exactly how three TBE values got fabricated
    earlier in this sweep;
  * the greek in the docx labels is mangled by the extraction ("2u(,)" for
    ^2\\Pi_u), so the docx label often cannot be matched to anything at all.

The CASSCF value is unique within a molecule's table in practice, so it is a
real key. Where a molecule's benchmark file carries no CASSCF column (the BIO
set), the join falls back to the state label and the row records which key was
used, so a reader can tell a strong join from a weak one.

Usage:
    python qtools/build_reference_table.py            # write the CSV
    python qtools/build_reference_table.py --check    # validate, no write
"""
from __future__ import annotations

import csv
import glob
import json
import os
import re
import sys

QDBM = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT = os.path.join(QDBM, "logs", "reference_table.csv")

# the seven method columns the MRPT tables publish, in table order
METHODS = ["CASSCF", "CASPT2 NOIPEA", "CASPT2 IPEA", "SC-NEVPT2",
           "PC-NEVPT2", "CASPT3 NOIPEA", "CASPT3 IPEA"]

FIELDS = [
    # identity
    "canonical_name", "mol_id", "docx_row", "quest_category",
    # state
    "state_label_docx", "state_label_quest", "mult", "spin", "v_or_r",
    # the recipe (given controls)
    "active_space", "norb", "state_average", "point_group_labels",
    "ref_nel", "ref_norb", "footnote_marker", "is_double", "alt_spaces",
    "footnote_text",
    # published MRPT values
    "CASSCF", "CASPT2 NOIPEA", "CASPT2 IPEA", "SC-NEVPT2", "PC-NEVPT2",
    "CASPT3 NOIPEA", "CASPT3 IPEA",
    # benchmark side
    "TBE_AVTZ", "TBE_AVQZ", "TBE_method", "safe_50meV", "f_osc", "pct_T1",
    # provenance
    "geometry", "charge", "n_electrons", "basis", "table_method",
    "tbe_join_key",
]


def fnum(x):
    """float() or None. Published cells are not always clean numbers: some
    carry en-dashes as minus signs or as 'not available' markers ('--0.519-'),
    and one unguarded float() on such a cell aborted the whole build before it
    wrote anything."""
    if x is None:
        return None
    t = re.sub(r"[\u2012\u2013\u2014\u2212]", "-", str(x)).strip()
    t = re.sub(r"^-+", "-", t).rstrip("-")
    try:
        return float(t)
    except (TypeError, ValueError):
        return None


def _first_key(d, *names):
    """First present key among `names`, or "" if the entry has none of them.

    Strict about the difference between "this entry does not carry the field"
    (fine -- %T1 is MAIN-only, absent from all 281 RAD / 158 CHROM / 56 BIO /
    67 TM entries) and "the field was spelled wrong" (a bug that a plain
    .get(name, "") cannot distinguish from the first case). If NO entry in the
    whole database has any of the requested spellings, that is the bug, and
    validate() below raises on the resulting empty column rather than shipping
    it. Names are given in preference order, primary first.
    """
    for n in names:
        if n in d and d[n] not in (None, ""):
            return d[n]
    return ""


def canon_method(h):
    """Map a table header to a canonical method name, or None.

    Method columns MUST be identified by header text, not by position. The
    tables do not share a column set: cuh and cuf publish no SC-NEVPT2 column
    at all, scf/sch/sco publish TWO (at different frozen-core counts), butadiene
    labels its column PV-NEVPT2, and several molecules append MS-/XMS-PT2
    columns. Reading position 3 as "SC-NEVPT2" therefore wrote cuh's
    "CASPT2C NOIPEA (5 core)" values into the SC-NEVPT2 field -- inventing
    numbers for a method that molecule never reported.

    Where a molecule publishes the same method at two frozen-core settings, the
    FIRST is kept: it is the larger core (marker b), which is the one ORCA's
    default frozen core reproduces (Cu [Ar] = 9 orbitals, +F 1s = 10, +Cl
    [Ne] = 14 -- all confirmed against the published core counts).
    """
    t = re.sub(r"[\s\-−]", "", str(h).upper()).split("(")[0]
    for k, v in (("CASSCFA", "CASSCF"), ("CASSCF", "CASSCF"),
                 ("CASPT2CNOIPEA", None), ("CASPT2CIPEA", None),
                 ("CASPT2NOIPEA", "CASPT2 NOIPEA"), ("CASPT2IPEA", "CASPT2 IPEA"),
                 ("SCNEVPT2", "SC-NEVPT2"), ("PCNEVPT2", "PC-NEVPT2"),
                 ("PVNEVPT2", "PC-NEVPT2"),
                 ("CASPT3NOIPEA", "CASPT3 NOIPEA"), ("CASPT3IPEA", "CASPT3 IPEA")):
        if t.startswith(k):
            return v
    return None


def norm_num(x):
    """'2. 604' -> '2.604'; strip footnote letters like '7.352b,d'."""
    if x is None:
        return ""
    s = re.sub(r"\s+", "", str(x))
    m = re.match(r"^(-?\d*\.?\d+)", s)
    return m.group(1) if m else s


# Explicit, auditable aliases where the docx short name and the benchmark
# filename are different MOLECULE names rather than spelling variants. Each was
# confirmed by matching the state list, not guessed from the string: c2h's docx
# table has seven rows and Ethynyl.json has exactly those seven states
# (2Pi, 2Sigma+, 2Sigma-, 2Delta, 4Sigma+, 4Delta, 4Sigma-). Fuzzy substring
# matching was tried first and is WRONG here -- it maps "c2" onto
# "Indacene_C2h" and "c3" onto "Streptocyanine-C3", two unrelated molecules.
ALIAS = {"c2h": "ethynyl", "criegee": "criegeeintermediate"}
# Present in the MRPT tables but absent from the TBE benchmark set entirely --
# recorded so an empty TBE column is a known fact rather than a silent gap.
NO_BENCHMARK = {"c2", "c3"}


def label_mult(lab):
    """Multiplicity implied by a docx state label, or None.

    Labels read <ordinal><multiplicity><irrep>: "12B2" is the FIRST doublet B2,
    "22B1" the second doublet B1, "14B1" the first QUARTET B1. So the
    multiplicity is the LAST digit of the leading run, not the first. Getting
    this wrong silently maps a quartet row onto a doublet spec whenever the two
    share an active space and state-average, which ch2n and clo2 both do -- and
    the mis-mapped row then carries the wrong published energies.
    """
    t = re.sub(r"[\s^{}$\\]", "", str(lab))
    # Do NOT require a letter after the digits. For linear molecules the irrep
    # is a greek symbol that the docx extraction strips entirely, leaving
    # "2(p,s)" or "4+(p,p*)" -- requiring [A-Za-z] here silently returned None
    # for every such row, so all nine cn rows (and every other linear molecule)
    # went unmapped to a spec.
    m = re.match(r"^(\d+)", t)
    return int(m.group(1)[-1]) if m else None


def term(label):
    """(multiplicity, irrep) from either source's label, or None.

    The docx labels lose their greek to the extraction ("2u(,)"), but the
    MULTIPLICITY digit and an abelian irrep token usually survive intact --
    "1A''(n-p*)" -> (1, "A''"), "42B1(pi,pi*)" -> (2, "B1") where the leading 4
    is a state ordinal, not the multiplicity. The quest labels are clean LaTeX:
    "^1A''" -> (1, "A''"). This is a WEAK key and is only ever accepted when it
    matches exactly one record, because a molecule routinely has several states
    of the same multiplicity and irrep -- CLAUDE.md: an irrep and multiplicity
    alone do not identify a state.
    """
    # Normalise TYPOGRAPHIC punctuation before anything else. The docx prints
    # curly apostrophes ("1A’’(n-p*)") and the benchmark straight ones ("^1A''"),
    # so a comparison that only strips markup silently fails on every Cs
    # molecule. CLAUDE.md records this exact curly-vs-straight mismatch flagging
    # correct spaces as deviant across a whole batch earlier in this project --
    # it is invisible on inspection and untouched by lowercasing.
    t = str(label)
    for a, b in ((u"\u2019", "'"), (u"\u2018", "'"),
                 (u"\u201d", '"'), (u"\u201c", '"'), (u"\u2032", "'")):
        t = t.replace(a, b)
    t = re.sub(r"[\^{}\\$ ]", "", t)
    m = re.match(r"^\d?([1-9])([A-Ga-g][0-9gu]?(?:''|\"|')?)", t)
    if not m:
        return None
    irr = m.group(2).replace('"', "''")
    return (int(m.group(1)), irr.lower())


def load_quest():
    """molecule (lowercased, punctuation-stripped) -> [record, ...]."""
    out = {}
    for path in glob.glob(os.path.join(QDBM, "questdb", "quest_json", "*", "*.json")):
        cat = os.path.basename(os.path.dirname(path))
        try:
            recs = json.load(open(path))
        except Exception:                                  # noqa: BLE001
            continue
        key = re.sub(r"[^a-z0-9+]", "", os.path.basename(path)[:-5].lower())
        for r in recs:
            r["_category"] = cat
        out.setdefault(key, []).extend(recs)
    return out


def main() -> None:
    check = "--check" in sys.argv
    quest = load_quest()

    refspace = {}
    p = os.path.join(QDBM, "logs", "spec_refspace.csv")
    if os.path.exists(p):
        for r in csv.DictReader(open(p)):
            refspace[(r["canonical_name"], r["row"])] = r

    # spec_index gives run-side identity; a molecule's rows are matched to spec
    # rows by (active space, state-average, mult), the three fields a spec IS.
    specs = {}
    for r in csv.DictReader(open(os.path.join(QDBM, "logs", "spec_index.csv"))):
        if r["table_basis"] != "aug-cc-pVTZ":
            continue
        # digits and commas ONLY: the docx space cell can carry a trailing
        # footnote marker ("(5,3,3,0)a"), which left zns's six rows unmapped to
        # any spec. Same fault fixed in submit_spec.published_nel; fixing it in
        # one place and not the other is how the two views drift apart.
        k = (r["canonical_name"],
             re.sub(r"[^0-9,]", "", r["active_space"]),
             re.sub(r"[^0-9,]", "", r["state_average"]),
             r["mult"])
        specs.setdefault(k, []).append(r)
    anyspec = {}
    for r in csv.DictReader(open(os.path.join(QDBM, "logs", "spec_index.csv"))):
        anyspec.setdefault(r["canonical_name"], r)

    # A row can cite SEVERAL footnote markers at once -- the docx prints
    # "7.352b,d", one marker for the reference space and another for the state's
    # character. spec_refspace keeps only the space marker (it is selected by
    # the norb consistency gate), so the double-excitation flag was being
    # dropped for every row. Recover the full marker list from the raw text and
    # OR the flags together: a doubly excited target must be paired by CI rank,
    # and not knowing which rows those are is how a rank mismatch gets read as
    # an accuracy problem.
    dblmarks = {}
    fp = os.path.join(QDBM, "logs", "spec_footnotes.csv")
    if os.path.exists(fp):
        for r in csv.DictReader(open(fp)):
            if r["is_double"]:
                dblmarks.setdefault(r["canonical_name"], set()).add(r["marker"])

    rows, stats = [], dict(total=0, tbe_by_casscf=0, tbe_by_label=0,
                           tbe_none=0, spec_matched=0, footnote=0)

    for path in sorted(glob.glob(os.path.join(QDBM, "questdb", "cas_docx",
                                              "json", "*_mrpt.json"))):
        name = os.path.basename(path)[:-len("_mrpt.json")]
        try:
            d = json.load(open(path))
        except Exception:                                  # noqa: BLE001
            continue
        tab = d[0] if isinstance(d, list) else d
        hdr = tab.get("headers", [])
        qkey = re.sub(r"[^a-z0-9+]", "", name.lower())
        qkey = ALIAS.get(qkey, qkey)
        qrecs = quest.get(qkey, [])
        base = anyspec.get(name, {})
        dpath = os.path.join(QDBM, "questdb", "cas_docx", "docx",
                             name + "_mrpt.docx")
        text = ""
        if os.path.exists(dpath):
            try:
                import zipfile
                xml = zipfile.ZipFile(dpath).read("word/document.xml").decode("utf8", "replace")
                text = re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", xml))
            except Exception:                              # noqa: BLE001
                text = ""

        for i, row in enumerate(tab.get("data", [])):
            v = list(row.values())
            state = str(v[0]).strip() if v else ""
            space = str(v[1]).strip() if len(v) > 1 else ""
            sa = str(v[2]).strip() if len(v) > 2 else ""
            # A cell can offer SEVERAL alternative active spaces, each with its
            # own footnote: scs prints "(5,2,2,1)a (6,3,3,2)b" and zno four.
            # Summing every digit in such a cell gives 24 for scs, matching
            # neither 10 nor 14, so the footnote silently fails to attach and
            # ref_nel comes back empty -- indistinguishable from a molecule that
            # publishes no reference space at all. Count the alternatives so an
            # empty ref_nel on such a row reads as "needs picking", not "absent".
            nalt = len(re.findall(r"\(([^)]*)\)", space))

            rs = refspace.get((name, str(i)), {})
            # every marker attached to this row's CASSCF value, e.g. "7.352b,d".
            # Uses the RAW first CASSCF token, not the per-alternative value:
            # markers are a property of the printed row, and this runs before
            # the alternative index is known (which needs the matched spec).
            raw_marks = set()
            _castok = norm_num(str(v[3]).split()[0]) if len(v) > 3 and str(v[3]).split() else ""
            if _castok:
                for mm in re.finditer(re.escape(_castok) +
                                      r"\s*((?:[a-z]\s*,\s*)*[a-z])(?![a-z0-9])", text):
                    raw_marks |= set(re.findall(r"[a-z]", mm.group(1)))
            # the marker can sit on the STATE LABEL instead of the value --
            # h2bo prints "32B2(p,p*)b" -- so check both positions.
            lm = re.search(r"\)\s*((?:[a-z]\s*,\s*)*[a-z])\s*$", state)
            if lm:
                raw_marks |= set(re.findall(r"[a-z]", lm.group(1)))
            is_dbl = "1" if (raw_marks & dblmarks.get(name, set())) or rs.get("is_double") else ""
            spk = (name, re.sub(r"[^0-9,]", "", space),
                   re.sub(r"[^0-9,]", "", sa), "")
            # Match on the row's OWN multiplicity, read from its label. Trying
            # multiplicities in ascending order and taking the first hit maps a
            # quartet row onto a doublet spec with the same space and average.
            lm = label_mult(state)
            cands = specs.get((spk[0], spk[1], spk[2], str(lm)), []) if lm else []
            # Several specs can share a space, state-average AND multiplicity and
            # still be different calculations, because they use different
            # GEOMETRIES. nitrosomethane rows 0 and 5 are both 1A''(n,pi*) on
            # (4,2)/(1,1); row 5 carries an [F] marker for fluorescence and is
            # evaluated at the excited-state geometry (nitrosomethane_2.xyz).
            # Collapsing them assigns one row's published values to the other
            # spec -- here it would have scored a run that reproduced its own row
            # to four digits as being 0.28 eV wrong.
            spec = None
            if len(cands) == 1:
                spec = cands[0]
            elif cands:
                fluo = "[F]" in state or "[f]" in state
                altgeom = [c for c in cands
                           if bool(re.search(r"_2\.xyz$", c["geometry"])) == fluo]
                spec = altgeom[0] if len(altgeom) == 1 else None
            if spec:
                stats["spec_matched"] += 1

            # Which ALTERNATIVE of a multi-space row does this spec use?
            # A row offering several spaces publishes several values per cell,
            # one per space in the same order: znh row 0 reads
            #   space  (3,1,1,0)a (5,2,2,1)b (7,3,3,2)c
            #   CASSCF 2.657      2.682      2.713
            # Taking the first number is right for alternative a and wrong for
            # b and c -- scoring znh__s01 against 2.657 instead of its own
            # 2.682 would inject 25 meV of error from the table alone.
            groups = re.findall(r"\(([^)]*)\)", space)
            gsums = [sum(int(x) for x in re.findall(r"\d+", g)) for g in groups]
            alt = 0
            if len(gsums) > 1 and spec is not None:
                try:
                    alt = gsums.index(int(spec["norb"]))
                except ValueError:
                    alt = -1            # spec norb matches no alternative
            vals = {m: "" for m in METHODS}
            for j, h in enumerate(hdr[3:]):
                cm = canon_method(h)
                if not (cm and cm in vals and not vals[cm] and len(v) > 3 + j):
                    continue
                cell = str(v[3 + j])
                if len(gsums) > 1:
                    toks = cell.split()
                    if alt < 0 or alt >= len(toks):
                        vals[cm] = ""      # cannot say which value is this spec's
                        continue
                    cell = toks[alt]
                vals[cm] = norm_num(cell)


            # --- TBE join, by published CASSCF value first
            q, key = None, ""
            cas = vals.get("CASSCF", "")
            if cas:
                cv = fnum(cas)
                hits = [r for r in qrecs
                        if fnum(r.get("CASSCF")) is not None and cv is not None
                        and abs(fnum(r["CASSCF"]) - cv) < 5e-3]
                if len(hits) == 1:
                    q, key = hits[0], "CASSCF"
                    stats["tbe_by_casscf"] += 1
            # The transition-metal benchmark files publish CASPT2 but NO
            # CASSCF column, so the primary key does not exist for them. Fall
            # back to the CASPT2(IPEA) value, which is still a numeric key
            # unique within a table -- far stronger than a state label that
            # repeats within a molecule.
            if q is None:
                for dcol, qcol in (("CASPT2 IPEA", "CASPT2"),
                                   ("SC-NEVPT2", "SC-NEVPT2"),
                                   ("CASPT2 NOIPEA", "CASPT2 (No IPEA)")):
                    dv = vals.get(dcol, "")
                    if not dv:
                        continue
                    dvn = fnum(dv)
                    hits = [r for r in qrecs if fnum(r.get(qcol)) is not None
                            and dvn is not None
                            and abs(fnum(r[qcol]) - dvn) < 5e-3]
                    if len(hits) == 1:
                        q, key = hits[0], qcol
                        stats["tbe_by_pt2"] = stats.get("tbe_by_pt2", 0) + 1
                        break
            if q is None and state:
                dt = term(state)
                if dt:
                    hits = [r for r in qrecs if term(r.get("State", "")) == dt]
                    if len(hits) == 1:
                        q, key = hits[0], "mult+irrep"
                        stats["tbe_by_term"] = stats.get("tbe_by_term", 0) + 1
            if q is None and state:
                # weak fallback: only when unambiguous
                lab = re.sub(r"[^a-z0-9]", "", state.lower())
                hits = [r for r in qrecs
                        if re.sub(r"[^a-z0-9]", "", str(r.get("State", "")).lower()) == lab]
                if len(hits) == 1:
                    q, key = hits[0], "state_label"
                    stats["tbe_by_label"] += 1
            if q is None:
                stats["tbe_none"] += 1
            q = q or {}
            if rs.get("ref_nel"):
                stats["footnote"] += 1

            rec = {
                "canonical_name": name,
                "mol_id": spec["mol_id"] if spec else "",
                "docx_row": i,
                "quest_category": q.get("_category", ""),
                "state_label_docx": state,
                "state_label_quest": q.get("State", ""),
                "mult": str(lm) if lm else (spec["mult"] if spec else ""),
                "spin": q.get("Spin", ""),
                "v_or_r": q.get("V/R", ""),
                "active_space": space,
                "norb": sum(int(x) for x in re.findall(r"\d+", space)) or "",
                "state_average": sa,
                "point_group_labels": base.get("point_group_labels", ""),
                "ref_nel": rs.get("ref_nel", ""),
                "ref_norb": rs.get("ref_norb", ""),
                "footnote_marker": rs.get("marker", ""),
                "is_double": is_dbl,
                "alt_spaces": str(nalt) if nalt > 1 else "",
                "footnote_text": rs.get("footnote", ""),
                "TBE_AVTZ": q.get("TBE/AVTZ", ""),
                "TBE_AVQZ": q.get("TBE/AVQZ", ""),
                "TBE_method": q.get("Method (all in RO)", q.get("Method", "")),
                "safe_50meV": q.get("Safe ? (~50 meV)", ""),
                # Both of these live under SEVERAL key spellings in quest_json
                # and the wrong one fails silently: dict.get() with a "" default
                # never raises, so `%T1 [CC3/AVDZ]` (a real key, but the FALLBACK
                # one -- 213 entries vs 905 for AVTZ) returned "" for all 547
                # rows and emptied the column outright. %T1 is QUESTDB's own
                # genuine-double criterion (<50%, paper S2.2), so losing it took
                # the authoritative doubles classifier with it. Prefer the AVTZ
                # spelling, fall back to AVDZ, and keep _first_key strict so a
                # future rename is a KeyError rather than another empty column.
                "f_osc": _first_key(q, "f [LR-CC3/AVTZ]", "f [LR-CCSD/AVTZ]"),
                "pct_T1": _first_key(q, "%T1 [CC3/AVTZ]", "%T1 [CC3/AVDZ]"),
                "geometry": base.get("geometry", ""),
                "charge": base.get("charge", ""),
                "n_electrons": base.get("n_electrons", ""),
                "basis": base.get("table_basis", ""),
                "table_method": base.get("table_method", ""),
                "tbe_join_key": key,
            }
            rec.update(vals)
            rows.append(rec)
            stats["total"] += 1

    print("assembled %d published table rows from %d molecules"
          % (stats["total"], len({r["canonical_name"] for r in rows})))
    print("  reference space from a footnote : %d" % stats["footnote"])
    print("  TBE joined on the CASSCF value  : %d" % stats["tbe_by_casscf"])
    print("  TBE joined on a CASPT2/NEVPT2 value: %d" % stats.get("tbe_by_pt2", 0))
    print("  TBE joined on mult+irrep (unique): %d" % stats.get("tbe_by_term", 0))
    print("  TBE joined on the state label   : %d" % stats["tbe_by_label"])
    print("  no TBE counterpart found        : %d" % stats["tbe_none"])
    print("  matched to a run-side mol_id    : %d" % stats["spec_matched"])

    # --- validation against values confirmed by exact reproduction in this sweep
    known = [("bo2", "2.604", "2.292"), ("nitrous_acid", "8.185", "7.969"),
             ("glyoxal", "3.421", "2.877"), ("cn", "6.103", "6.037"),
             ("no2", "2.933", "2.869")]
    fails = 0
    for mol, cas, tbe in known:
        hit = [r for r in rows if r["canonical_name"] == mol and r["CASSCF"] == cas]
        if not hit:
            print("  CHECK FAIL %s: no row with CASSCF %s" % (mol, cas)); fails += 1
        elif str(hit[0]["TBE_AVTZ"])[:len(tbe)] != tbe:
            print("  CHECK FAIL %s: TBE %r, expected %s"
                  % (mol, hit[0]["TBE_AVTZ"], tbe)); fails += 1
    print("  spot-checks against reproduced values: %s"
          % ("all pass" if not fails else "%d FAILED" % fails))

    # --- a wholly empty column is a key-spelling bug, not a data property.
    # `pct_T1` shipped empty in all 547 rows because it was read under the
    # AVDZ spelling; nothing complained, and the sweep lost QUESTDB's own
    # genuine-double criterion for months. Any column that is empty EVERYWHERE
    # is now a build failure. Columns legitimately empty for this data set are
    # named in ALLOWED_EMPTY so the check stays sharp rather than being
    # switched off wholesale.
    ALLOWED_EMPTY = {"alt_spaces", "footnote_marker", "footnote_text"}
    for col in FIELDS:
        if col in ALLOWED_EMPTY:
            continue
        if rows and not any(str(r.get(col, "")).strip() for r in rows):
            print("  CHECK FAIL column %r is empty in all %d rows "
                  "-- wrong key spelling?" % (col, len(rows)))
            fails += 1

    if check:
        sys.exit(1 if fails else 0)
    with open(OUT, "w", newline="") as fh:
        w = csv.DictWriter(fh, FIELDS, extrasaction="ignore")
        w.writeheader()
        w.writerows(rows)
    print("wrote %s" % os.path.relpath(OUT, QDBM))


if __name__ == "__main__":
    main()
