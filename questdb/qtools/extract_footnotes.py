#!/usr/bin/env python3
"""Pull the footnote lines out of every *_mrpt.docx and cross-check `nel`.

`build_spec_index.py` reads the TABLE and never saw the footnotes underneath
it. Those footnotes carry two things the sweep needs and was deriving or
missing:

  * the published reference space, "Using reference (11e, 10o) full valence
    active space" -- i.e. `nel` stated outright, for every molecule whose
    table carries the marker. Where present this REPLACES the derivation in
    qtools/derive_nel.py, and where the two agree it is independent
    confirmation of it (sweep_notes S28 was established from three cases
    confirmed by reproduction; this checks it against every labelled table at
    once, for free).
  * per-state character notes, above all "Involving strong double (...)
    character". A doubly-excited target has to be paired by CI excitation RANK
    and cannot be matched to a computed single however close the energy
    (CLAUDE.md, "Classifying the computed side"), and a frontier window can
    keep returning only singles at any practical root count. Knowing which
    rows those are BEFORE scoring is what stops a rank mismatch being read as
    an accuracy problem.

Output: logs/spec_footnotes.csv with one row per (molecule, marker).
With --check it additionally compares each published nel against the valence
derivation and reports agreements and disagreements separately -- a
disagreement is a finding about that molecule, not a reason to adjust the
rule.

Usage:  python qtools/extract_footnotes.py [--check]
"""
from __future__ import annotations

import csv
import glob
import os
import re
import sys
import zipfile

QDBM = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(QDBM, "qtools"))

# "a Using reference ( 11 e, 10 o) full valence active space."
# Digits can be split by whitespace inside the number: cuf prints "(12e,1 5 o)"
# and cuh "( 11 e, 10 o)", because the docx runs are broken mid-token. Allowing
# internal spaces and rejoining is what makes cuf's space readable at all --
# without it the row reports "no published nel" and the value gets derived
# instead of read.
REF_SPACE = re.compile(r"\(\s*(\d[\d\s]*?)\s*e\s*,\s*(\d[\d\s]*?)\s*o\s*\)", re.I)


def _num(s):
    return int(re.sub(r"\s+", "", s))
# a footnote starts as a lone marker letter after the last table cell
# The leading-word list was a mistake: it silently dropped every footnote whose
# sentence begins with a word not on it. cuh/cuf/cucl all read "All calculations
# using a (12e,15o) active space ...", so their reference spaces were reported as
# absent when they were published in full. A whitelist of sentence openings is a
# guess about phrasing; anchor on the MARKER plus a capital letter instead, and
# let the content filters (a cited (Ne,No), or the word "double") decide what is
# useful. An over-permissive pattern here costs a few junk rows in a CSV; an
# over-strict one costs real published data, silently -- and CLAUDE.md's rule is
# to confirm what a null result was searched against before believing it.
FOOTNOTE = re.compile(r"(?:^|\s)([a-z])\s+([A-Z][^.]{10,400}\.)")


def doc_text(path: str) -> str:
    xml = zipfile.ZipFile(path).read("word/document.xml").decode("utf8", "replace")
    return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", xml))


def footnotes(text: str):
    """-> [(marker, sentence)] from the tail of the document."""
    return [(m.group(1), re.sub(r"\s+", " ", m.group(2)).strip())
            for m in FOOTNOTE.finditer(text)]


def row_markers(text: str, cas_values):
    """CASSCF value -> footnote marker, read from the RAW document text.

    The marker is attached to the CASSCF NUMBER, not to the state label --
    beh prints "2.585 a", "5.397 b" -- and the json extraction dropped it, so
    it has to be recovered here. Values are matched literally and a value that
    appears more than once in the table is left unmapped rather than guessed
    at, since two rows sharing a printed CASSCF value cannot be told apart
    this way.

    This matters because a molecule can use a DIFFERENT reference space per
    row: beh has seven, from (3e,5o) full valence up to (3e,9o) full valence
    plus four Rydberg orbitals. Taking the table's first footnote for every
    row would compute the wrong space for eight of its eleven states.
    """
    out = {}
    for v in cas_values:
        if not v:
            continue
        hits = list(re.finditer(re.escape(v) + r"\s+([a-z])(?![a-z])", text))
        if len(hits) == 1:
            out[v] = hits[0].group(1)
        elif len(hits) > 1:
            markers = {h.group(1) for h in hits}
            if len(markers) == 1:
                out[v] = hits[0].group(1)
            else:
                out[v] = ""      # ambiguous: recorded as unknown, never guessed
    return out


def main() -> None:
    check = "--check" in sys.argv
    rows = []
    for path in sorted(glob.glob(os.path.join(QDBM, "questdb", "cas_docx",
                                              "docx", "*_mrpt.docx"))):
        name = os.path.basename(path)[:-len("_mrpt.docx")]
        try:
            text = doc_text(path)
        except Exception as e:                        # noqa: BLE001
            print("%-22s UNREADABLE: %s" % (name, e))
            continue
        for marker, sentence in footnotes(text):
            m = REF_SPACE.search(sentence)
            rows.append(dict(
                canonical_name=name, marker=marker, text=sentence,
                ref_nel=str(_num(m.group(1))) if m else "",
                ref_norb=str(_num(m.group(2))) if m else "",
                is_double="1" if re.search(r"double", sentence, re.I) else ""))

    # per-row reference space: which footnote each table row actually cites
    import json
    refrows = []
    for path in sorted(glob.glob(os.path.join(QDBM, "questdb", "cas_docx",
                                              "json", "*_mrpt.json"))):
        name = os.path.basename(path)[:-len("_mrpt.json")]
        dpath = os.path.join(QDBM, "questdb", "cas_docx", "docx",
                             name + "_mrpt.docx")
        if not os.path.exists(dpath):
            continue
        try:
            text = doc_text(dpath)
            d = json.load(open(path))
        except Exception:                             # noqa: BLE001
            continue
        tab = d[0] if isinstance(d, list) else d
        data = tab.get("data", [])
        cas = []
        for r in data:
            v = list(r.values())
            cas.append(str(v[3]).strip() if len(v) > 3 else "")
        mk = row_markers(text, cas)
        notes = {m: s for m, s in footnotes(text)}
        for i, r in enumerate(data):
            v = list(r.values())
            space = str(v[1]) if len(v) > 1 else ""
            ssum = sum(int(x) for x in re.findall(r"\d+", space)) or None

            marker = mk.get(cas[i], "")
            sentence = notes.get(marker, "")
            m = REF_SPACE.search(sentence) if sentence else None

            # A row's per-irrep space must SUM to the norb its footnote cites.
            # That is a structural constraint, free, and it does real work:
            # with a plain "fall back to footnote a" rule, 114 of 434 rows came
            # out inconsistent -- acetone row 1 has (4,2,1,0)=7 against a cited
            # 6, benzene rows (0,0,0,0,4,1,2,2)=9 against a cited 6 -- because
            # those rows carry their own marker that the value match missed.
            # So instead of guessing, disambiguate BY the constraint: if
            # exactly one of this molecule's footnotes cites a norb equal to
            # the row's own space sum, that is the row's footnote.
            if (not m or (ssum and _num(m.group(2)) != ssum)) and ssum:
                cands = []
                for mk2, s2 in notes.items():
                    m2 = REF_SPACE.search(s2)
                    if m2 and _num(m2.group(2)) == ssum:
                        cands.append((mk2, s2, m2))
                if len(cands) == 1:
                    marker, sentence, m = cands[0]
                elif len(cands) > 1 and marker in [c[0] for c in cands]:
                    marker, sentence, m = [c for c in cands if c[0] == marker][0]
                elif len(cands) > 1:
                    marker, sentence, m = "", "", None   # ambiguous, not guessed

            # only fall back to the table-wide footnote when it is CONSISTENT
            if not m and not marker:
                s2 = notes.get("a", "")
                m2 = REF_SPACE.search(s2) if s2 else None
                if m2 and (not ssum or _num(m2.group(2)) == ssum):
                    sentence, m, marker = s2, m2, "a"
            refrows.append(dict(
                canonical_name=name, row=i,
                state=str(v[0]) if v else "",
                active_space=str(v[1]) if len(v) > 1 else "",
                state_average=str(v[2]) if len(v) > 2 else "",
                casscf=cas[i], marker=marker,
                ref_nel=str(_num(m.group(1))) if m else "",
                ref_norb=str(_num(m.group(2))) if m else "",
                is_double="1" if re.search(r"double", sentence or "", re.I) else "",
                footnote=sentence))
    rp = os.path.join(QDBM, "logs", "spec_refspace.csv")
    with open(rp, "w", newline="") as fh:
        w = csv.DictWriter(fh, ["canonical_name", "row", "state", "active_space",
                                "state_average", "casscf", "marker", "ref_nel",
                                "ref_norb", "is_double", "footnote"])
        w.writeheader()
        w.writerows(refrows)
    got = sum(1 for r in refrows if r["ref_nel"])
    print("wrote %s: %d table rows, %d with a published reference space"
          % (os.path.relpath(rp, QDBM), len(refrows), got))

    out = os.path.join(QDBM, "logs", "spec_footnotes.csv")
    with open(out, "w", newline="") as fh:
        w = csv.DictWriter(fh, ["canonical_name", "marker", "ref_nel",
                                "ref_norb", "is_double", "text"])
        w.writeheader()
        w.writerows(rows)
    withnel = [r for r in rows if r["ref_nel"]]
    doubles = [r for r in rows if r["is_double"]]
    print("wrote %s: %d footnotes over %d molecules; %d state a reference "
          "space, %d flag double-excitation character"
          % (os.path.relpath(out, QDBM), len(rows),
             len({r["canonical_name"] for r in rows}), len(withnel), len(doubles)))

    if not check:
        return

    import derive_nel as D
    spec = {}
    for r in csv.DictReader(open(os.path.join(QDBM, "logs", "spec_index.csv"))):
        if r["table_basis"] == "aug-cc-pVTZ":
            spec.setdefault(r["canonical_name"], r)

    agree, differ, skipped = [], [], []
    for r in withnel:
        s = spec.get(r["canonical_name"])
        if not s:
            skipped.append((r["canonical_name"], "no in-scope spec row"))
            continue
        geom = os.path.join(QDBM, s["geometry"])
        if not os.path.exists(geom):
            skipped.append((r["canonical_name"], "geometry missing"))
            continue
        try:
            atoms = D.atoms_from_xyz(geom)
            _, _, nv, nve = D.full_valence(atoms, int(s["charge"]))
        except SystemExit as e:                       # noqa: BLE001
            skipped.append((r["canonical_name"], str(e)))
            continue
        pub_nel, pub_norb = int(r["ref_nel"]), int(r["ref_norb"])
        rec = (r["canonical_name"], pub_nel, nve, pub_norb, nv)
        (agree if (pub_nel == nve and pub_norb == nv) else differ).append(rec)

    print("\nvalence derivation vs PUBLISHED reference space")
    print("  agree: %d" % len(agree))
    for n, pn, dn, po, do in agree:
        print("    %-20s (%2de,%2do) published == derived" % (n, pn, po))
    if differ:
        print("  DIFFER: %d -- each is a finding about that molecule, "
              "not a reason to retune the rule" % len(differ))
        for n, pn, dn, po, do in differ:
            print("    %-20s published (%2de,%2do)  derived (%2de,%2do)"
                  % (n, pn, po, dn, do))
    if skipped:
        print("  not compared: %d" % len(skipped))
        for n, why in skipped[:10]:
            print("    %-20s %s" % (n, why))


if __name__ == "__main__":
    main()
