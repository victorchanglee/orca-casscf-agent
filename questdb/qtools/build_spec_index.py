#!/usr/bin/env python3
"""Step 0: map every cas/docx molecule to its geometry and its distinct specs.

Writes, under logs/:
  spec_index.csv      one row per spec == one %casscf block to run
  spec_states.csv     one row per (published state, active space) pair
  molecule_notes.csv  each table's caption (method/basis) and its footnotes

Read from the docx, not cas/json: docx2json.py drops <w:sym>, Symbol-font
runs and super/subscripts, all three of which are load-bearing here (see
qtools/docx_tables.py), and it keeps only the first table of the two
molecules that carry two.

A "spec" is one %casscf block: TASK.md Step 0 groups rows by (active
space, state-average, multiplicity).  Three refinements the tables force:

  * the docx table index, because cucl and cuh carry a second table at a
    different basis (aug-cc-pVDZ) that is out of scope for this sweep;
  * the `[F]` marker, which means the row was computed at the
    fluorescence (excited-state) geometry -- a different structure and, in
    three of the five cases, a different point group;
  * a row may list SEVERAL active spaces, in which case every value cell
    holds one number per space, positionally aligned.  Each of those is a
    separate spec that happens to score the same state.

The footnote letter on each CASSCF value points at a footnote naming the
reference space as `(Ne,No)`, so the published electron count is read
straight off the table per spec rather than derived; No is checked against
the sum of the per-irrep counts, and Ne against published_nel.json.
"""
import csv
import glob
import json
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import docx_tables as D

QDBM = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DOCX = os.path.join(QDBM, "questdb", "cas", "docx")
STRUCT = os.path.join(QDBM, "questdb", "structures")
LOGS = os.path.join(QDBM, "logs")

Z = {"H": 1, "He": 2, "Li": 3, "Be": 4, "B": 5, "C": 6, "N": 7, "O": 8,
     "F": 9, "Ne": 10, "Na": 11, "Mg": 12, "Al": 13, "Si": 14, "P": 15,
     "S": 16, "Cl": 17, "Ar": 18, "K": 19, "Ca": 20, "Sc": 21, "Ti": 22,
     "V": 23, "Cr": 24, "Mn": 25, "Fe": 26, "Co": 27, "Ni": 28, "Cu": 29,
     "Zn": 30}

# cas/docx stem -> (structures/ stem, how it was resolved).  Everything not
# listed matches a structures/ file case-insensitively.  The `_1`/`_2`
# pairs are QUESTDB's ground- and excited-state geometries for the same
# species (the .xyz comment line says which); vertical transition energies
# are defined at the ground-state geometry, so `_1` is the control except
# on the `[F]` rows, which are handled separately below.
GEOM_OVERRIDE = {
    "c2": ("carbon_dimer", "docx caption reads 'carbon dimer'"),
    "c3": ("carbon_trimer", "docx caption reads 'carbon trimer'"),
    "c2h": ("ethynyl", "C2H is the ethynyl radical; docx caption 'C2H'"),
    "criegee": ("Criegee_intermediate", "docx caption \"Criegee's intermediate\""),
    "tin": ("TiN", "docx caption 'TiN' -- titanium nitride, not the element tin"),
    "cyanoacetylene": ("cyanoacetylene_1", "_1 is the ground-state geometry (xyz comment)"),
    "cyanogen": ("cyanogen_1", "_1 is the ground-state geometry (xyz comment)"),
    "diazomethane": ("diazomethane_1", "_1 is the ground-state geometry (xyz comment)"),
    "formaldehyde": ("formaldehyde_1", "_1 is the ground-state geometry (xyz comment)"),
    "ketene": ("ketene_1", "_1 is the ground-state geometry (xyz comment)"),
    "nitrosomethane": ("nitrosomethane_1", "_1 is the ground-state geometry (xyz comment)"),
    "streptocyanine": ("streptocyanine-c1",
                       "docx footnote '(8e,7o) ... two sigma_CN and two sigma*_CN' means exactly "
                       "two C-N bonds, i.e. the C1 member H2N-CH-NH2+ (8 atoms)"),
}

# Explicit, cited corrections to cells that contradict their own table.
# Keyed (molecule, table index, data-row index 0-based, column name).
# The original cell text is kept in the index alongside the note.
CELL_CORRECTIONS = {
    ("allyl", 0, 5, "Active space"): (
        "(4,2,0,1)",
        "docx reads (4,0,0,1) = 5 orbitals, but the footnote f these rows cite says "
        "(5e,7o), and the state-average asks for 2 roots in B1 -- impossible with 0 "
        "b1 active orbitals. Footnote f itemises 'valence pi, one valence sigma, 3s "
        "and two 3pz': allyl's three valence pi orbitals are 2 b1 + 1 a2, and sigma "
        "+ 3s + two 3pz are all a1, i.e. (a1,b1,b2,a2) = (4,2,0,1), summing to the "
        "7 orbitals the footnote states. Every other row in this table agrees with "
        "its own footnote, so this is a transcription slip in the b1 column."),
    ("allyl", 0, 6, "Active space"): (
        "(4,2,0,1)",
        "same row group as row 5 above -- both cite footnote f (5e,7o); see that note."),
}

CAPTION_RE = re.compile(r"Table\.?\s*(?P<method>[^/]+?)/(?P<basis>[A-Za-z0-9\-\+\*\(\)]+)\s+vertical")
TUPLE_RE = re.compile(r"\(\s*\d+(?:\s*,\s*\d+)*\s*\)")
# `(a':4,a":4)` -- the [F] rows name their own irreps because they are in a
# different point group from the rest of their table.
LABELLED_RE = re.compile(r"\(\s*([A-Za-z][\w'\"]*\s*:\s*\d+(?:\s*,\s*[A-Za-z][\w'\"]*\s*:\s*\d+)*)\s*\)")
FOOT_SUP_RE = re.compile(r"\^\{\s*[a-z]?(?:\s*,\s*[a-z])*\s*,?\s*\}")
# every tabulated number is written to exactly three decimals (verified
# across all 4162 value cells), which is what makes a cell holding several
# numbers with no separator -- '7.7467.528' -- unambiguously splittable.
VALUE_TOK_RE = re.compile(r"(-|\d+\.\d{3})")
NEL_NORB_RE = re.compile(r"\((\d+)\s*e\s*,\s*(\d+)\s*o\)")


def strip_markup(t):
    return re.sub(r"[_^]\{([^{}]*)\}", r"\1", t)


def read_xyz(path):
    lines = open(path).read().splitlines()
    n = int(lines[0].split()[0])
    comment = lines[1]
    atoms = [(p[0], float(p[1]), float(p[2]), float(p[3]))
             for p in (ln.split() for ln in lines[2:2 + n])]
    m = re.search(r"Charge:\s*([+-]?\d+)", comment)
    return atoms, (int(m.group(1)) if m else 0), comment


def parse_tuples(markup):
    """-> (values, labels_or_None); labels only for the label:count form."""
    txt = strip_markup(D.normalise(markup))
    lab = LABELLED_RE.findall(txt)
    if lab:
        pairs = [p.split(":") for p in lab[0].replace(" ", "").split(",")]
        return [tuple(int(v) for _k, v in pairs)], [k for k, _v in pairs]
    return ([tuple(int(x) for x in t[1:-1].replace(" ", "").split(","))
             for t in TUPLE_RE.findall(txt)], None)


def parse_state(markup):
    """Split a State cell into ordinal / multiplicity / term / character."""
    s = D.normalise(markup)
    if not s:
        return None
    foot, flag = "", ""
    m = re.search(r"\^\{([a-z](?:,[a-z])*)\}\s*$", s)
    if m:
        foot, s = m.group(1), s[: m.start()].strip()
    if "[F]" in s:
        flag, s = "F", s.replace("[F]", "")
    m = re.match(r"^(?P<ord>\d+)?\^\{(?P<mult>\d+)\}(?P<rest>.*)$", s)
    if not m:
        return None
    rest = m.group("rest")
    if "(" in rest:
        i = rest.index("(")
        term, char = rest[:i], rest[i + 1:]
        char = char[:-1] if char.endswith(")") else char
    else:
        term, char = rest, ""
    return {"ordinal": int(m.group("ord")) if m.group("ord") else None,
            "mult": int(m.group("mult")),
            "term": strip_markup(term).strip(), "term_markup": term.strip(),
            "character": strip_markup(char).strip(), "flag": flag, "footnote": foot,
            "label": strip_markup(s).strip(), "label_markup": D.normalise(markup)}


def parse_values(markup, n_expected):
    """-> [(value, footnote), ...] of length n_expected ('' where absent)."""
    s = D.normalise(markup)
    toks, i = [], 0
    while i < len(s):
        if s[i].isspace():
            i += 1
            continue
        m = VALUE_TOK_RE.match(s, i)
        if not m:
            fm = FOOT_SUP_RE.match(s, i)
            if fm:
                inner = re.sub(r"[^a-z]", "", fm.group(0))
                if toks and inner:
                    toks[-1] = (toks[-1][0], (toks[-1][1] + inner)[:1])
                i = fm.end()
                continue
            return [("", "")] * n_expected  # unrecognised cell, don't guess
        toks.append(("" if m.group(1) == "-" else m.group(1), ""))
        i = m.end()
    if len(toks) < n_expected:
        toks += [("", "")] * (n_expected - len(toks))
    return toks[:n_expected]


def parse_footnotes(markup):
    """`^{a} Using reference (10e,8o) ...` -> {'a': {text, nel, norb}}."""
    out = {}
    parts = re.split(r"\^\{\s*([a-z])\s*\}", " " + markup)
    for i in range(1, len(parts) - 1, 2):
        letter, body = parts[i], strip_markup(parts[i + 1]).strip()
        if not body or letter in out:
            continue
        m = NEL_NORB_RE.search(body)
        out[letter] = {"text": body,
                       "nel": int(m.group(1)) if m else "",
                       "norb": int(m.group(2)) if m else ""}
    return out


def main():
    os.makedirs(LOGS, exist_ok=True)
    struct = {os.path.basename(p)[:-4].lower(): os.path.basename(p)[:-4]
              for p in glob.glob(os.path.join(STRUCT, "*.xyz"))}
    spec_rows, state_rows, note_rows, problems = [], [], [], []

    # Cross-check only (TASK.md: "not a source of truth").  The per-spec (Ne,No)
    # actually used comes from the CASSCF footnote in the docx itself; this file
    # is a second opinion on it.  It is not shipped with the QUESTDB data, so
    # when it is absent the cross-check is recorded as unavailable rather than
    # silently passing -- and rather than being reconstructed from the same
    # footnotes it exists to check.
    nel_path = os.path.join(QDBM, "questdb", "cas", "published_nel.json")
    if os.path.exists(nel_path):
        published_nel = json.load(open(nel_path))
        nel_source = "published_nel.json"
    else:
        published_nel = {}
        nel_source = "UNAVAILABLE (published_nel.json absent; nel from docx footnote only)"
        problems.append("published_nel.json absent at %s -- per-spec nel cross-check skipped; "
                        "ref_nel comes from the docx CASSCF footnote alone" % nel_path)

    for path in sorted(glob.glob(os.path.join(DOCX, "*_mrpt.docx"))):
        mol = os.path.basename(path)[: -len("_mrpt.docx")]
        if mol in GEOM_OVERRIDE:
            geom_stem, geom_note = GEOM_OVERRIDE[mol]
            geom_match = "resolved"
        elif mol.lower() in struct:
            geom_stem, geom_note, geom_match = struct[mol.lower()], "case-insensitive stem match", "exact"
        else:
            problems.append("no geometry for %s" % mol)
            continue
        geom_path = os.path.join(STRUCT, geom_stem + ".xyz")
        atoms, charge, comment = read_xyz(geom_path)
        ne = sum(Z[a[0]] for a in atoms) - charge
        elements = sorted({a[0] for a in atoms})

        xml = D.document_xml(path)
        tables = D.read_tables(path, markup=True)
        foot_raw = D.footnotes(path, markup=True)
        foots = parse_footnotes(foot_raw)
        specs, order = {}, []

        for ti, tbl in enumerate(tables):
            cap = D.caption_before(xml, ti)
            cm = CAPTION_RE.search(cap)
            method = cm.group("method").strip() if cm else ""
            basis = cm.group("basis").strip() if cm else ""
            note_rows.append({"canonical_name": mol, "docx_table": ti, "caption": cap,
                              "method": method, "basis": basis,
                              "footnotes": foot_raw if ti == len(tables) - 1 else "",
                              "geometry_comment": comment})
            hdr = [strip_markup(h) for h in tbl[0]]
            try:
                i_state = hdr.index("State")
                i_act = next(i for i, h in enumerate(hdr) if h.startswith("Active space"))
                i_sa = next(i for i, h in enumerate(hdr) if h.startswith("State-average"))
            except (ValueError, StopIteration):
                problems.append("%s table %d: header not recognised: %r" % (mol, ti, hdr))
                continue
            hdr_irreps = re.search(r"\((.*)\)", hdr[i_act]).group(1).split(",")
            val_cols = [i for i, h in enumerate(hdr)
                        if i not in (i_state, i_act, i_sa)]
            prev_state = None
            for ri, row in enumerate(tbl[1:]):
                row = list(row) + [""] * (len(hdr) - len(row))
                corrections = []
                for col, idx in (("Active space", i_act), ("State-average", i_sa)):
                    fix = CELL_CORRECTIONS.get((mol, ti, ri, col))
                    if fix:
                        corrections.append("%s: docx %r -> %s (%s)"
                                           % (col, strip_markup(row[idx]), fix[0], fix[1]))
                        row[idx] = fix[0]
                st = parse_state(row[i_state])
                carried = ""
                if st is None:
                    if prev_state is not None and not D.normalise(row[i_state]):
                        st, carried = dict(prev_state), "same state as previous row (blank State cell)"
                    else:
                        problems.append("%s table %d: unparsed State %r" % (mol, ti, row[i_state]))
                        continue
                else:
                    prev_state = st
                act, act_lab = parse_tuples(row[i_act])
                sa, _sa_lab = parse_tuples(row[i_sa])
                if not act or not sa:
                    problems.append("%s table %d: unparsed space/SA %r %r"
                                    % (mol, ti, row[i_act], row[i_sa]))
                    continue
                if len(sa) not in (len(act), 1):
                    problems.append("%s table %d %s: %d spaces but %d state-averages"
                                    % (mol, ti, st["label"], len(act), len(sa)))
                    continue
                if (st["mult"] % 2 == 1) != (ne % 2 == 0):
                    problems.append("%s table %d: mult %d contradicts %d electrons (%s)"
                                    % (mol, ti, st["mult"], ne, st["label"]))
                nsp = len(act)
                cols = {hdr[i]: parse_values(row[i], nsp) for i in val_cols}
                for k in range(nsp):
                    key = (ti, act[k], sa[k if len(sa) > 1 else 0], st["mult"],
                           st["flag"], tuple(act_lab or hdr_irreps))
                    if key not in specs:
                        specs[key] = []
                        order.append(key)
                    vals = {h: {"value": cols[h][k][0], "footnote": cols[h][k][1]}
                            for h in cols}
                    specs[key].append({"state": st, "vals": vals, "carried": carried,
                                       "corrections": corrections,
                                       "space_index": k, "n_spaces": nsp,
                                       "method": method, "basis": basis,
                                       "irreps": act_lab or hdr_irreps,
                                       "irreps_from": "cell" if act_lab else "header"})

        for n, key in enumerate(order):
            ti, act, sa, mult, flag, _labs = key
            members = specs[key]
            m0 = members[0]
            spec = "s%02d" % n
            mol_id = "%s__%s" % (mol, spec)
            norb = sum(act)

            g_path, g_note, g_match, g_charge = geom_path, geom_note, geom_match, charge
            if flag == "F":
                alt = re.sub(r"_1$", "_2", geom_stem)
                alt = alt if alt != geom_stem else geom_stem + "_2"
                alt_path = os.path.join(STRUCT, alt + ".xyz")
                if os.path.exists(alt_path):
                    _a, g_charge, _c = read_xyz(alt_path)
                    g_path, g_match = alt_path, "resolved"
                    g_note = ("[F] row: fluorescence (excited-state) geometry per the xyz "
                              "comment; irrep labels come from the cell, not the header")
                else:
                    problems.append("%s %s: [F] row but no excited-state geometry" % (mol, spec))

            # reference (Ne,No) from the footnote carried by the CASSCF value
            ref_letters = sorted({m["vals"].get(h, {}).get("footnote", "")
                                  for m in members for h in m["vals"]
                                  if h.startswith("CASSCF")} - {""})
            ref_nel = sorted({foots[l]["nel"] for l in ref_letters
                              if l in foots and foots[l]["nel"] != ""})
            ref_norb = sorted({foots[l]["norb"] for l in ref_letters
                               if l in foots and foots[l]["norb"] != ""})
            nel_pub = sorted({p[0] for p in published_nel.get(mol, []) if p[1] == norb})
            if ref_norb and norb not in ref_norb:
                problems.append("%s %s: per-irrep counts sum to %d but footnote %s says %s orbitals"
                                % (mol, spec, norb, ref_letters, ref_norb))
            if ref_nel and nel_pub and not set(ref_nel) & set(nel_pub):
                problems.append("%s %s: footnote nel %s not in published_nel.json %s for norb=%d"
                                % (mol, spec, ref_nel, nel_pub, norb))

            spec_rows.append({
                "mol_id": mol_id, "canonical_name": mol, "spec": spec,
                "docx_table": ti, "table_method": m0["method"], "table_basis": m0["basis"],
                "geometry": os.path.relpath(g_path, QDBM),
                "geom_match": g_match, "geom_note": g_note, "geom_flag": flag,
                "charge": g_charge, "n_electrons": ne, "elements": ",".join(elements),
                "point_group_labels": ",".join(m0["irreps"]), "irreps_from": m0["irreps_from"],
                "active_space": ",".join(map(str, act)), "norb": norb,
                "state_average": ",".join(map(str, sa)), "n_roots_total": sum(sa),
                "mult": mult, "n_states_scored": len(members),
                "state_labels": " | ".join(m["state"]["label"] for m in members),
                "state_characters": " | ".join(m["state"]["character"] for m in members),
                "ref_space_footnote": ";".join(ref_letters),
                "ref_space_text": " || ".join(foots[l]["text"] for l in ref_letters if l in foots),
                "ref_nel": ";".join(map(str, ref_nel)),
                "ref_norb": ";".join(map(str, ref_norb)),
                "published_nel_for_norb": ";".join(map(str, nel_pub)),
                "published_nel_all": ";".join("%d,%d" % tuple(p) for p in published_nel.get(mol, [])),
                "state_flags": ";".join(sorted({m["state"]["flag"] for m in members} - {""})),
                "notes": ";".join(sorted({m["carried"] for m in members} - {""})),
                "cell_corrections": " || ".join(sorted({c for m in members for c in m["corrections"]})),
                "multi_space_row": "yes" if m0["n_spaces"] > 1 else "",
            })
            for m in members:
                st = m["state"]
                state_rows.append({
                    "mol_id": mol_id, "canonical_name": mol, "spec": spec,
                    "state_label": st["label"], "state_label_markup": st["label_markup"],
                    "mult": st["mult"], "ordinal": st["ordinal"] if st["ordinal"] is not None else "",
                    "term": st["term"], "character": st["character"],
                    "flag": st["flag"], "state_footnote": st["footnote"],
                    "space_index": m["space_index"], "n_spaces": m["n_spaces"],
                    "table_basis": m["basis"], "carried": m["carried"],
                    "values_json": json.dumps(m["vals"], ensure_ascii=False),
                })

    def dump(name, rows):
        with open(os.path.join(LOGS, name), "w", newline="") as fh:
            w = csv.DictWriter(fh, fieldnames=list(rows[0].keys()))
            w.writeheader()
            w.writerows(rows)

    dump("spec_index.csv", spec_rows)
    dump("spec_states.csv", state_rows)
    dump("molecule_notes.csv", note_rows)

    print("molecules %d   specs %d   scored (state,space) pairs %d"
          % (len({r["canonical_name"] for r in spec_rows}), len(spec_rows), len(state_rows)))
    intz = [r for r in spec_rows if r["table_basis"].lower() == "aug-cc-pvtz"]
    print("specs at aug-cc-pVTZ (in scope): %d" % len(intz))
    if problems:
        print("\nPROBLEMS (%d):" % len(problems))
        for p in problems:
            print("  " + p)
    else:
        print("no unparsed rows, no footnote/orbital-count contradictions")


if __name__ == "__main__":
    main()
