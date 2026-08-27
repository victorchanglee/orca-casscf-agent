"""Read the QUESTDB cas/docx tables with their typography intact.

The json/ copies under cas/json were produced by docx2json.py, which
loses two things the tables depend on:

  * `<w:sym>` elements -- every linear molecule's term symbol arrives as a
    bare multiplicity digit ('1' for the 1-Sigma+ state);
  * runs set in the **Symbol font** carrying ordinary ASCII -- 'p' for pi,
    's' for sigma, 'D'/'S' for Delta/Sigma.  These survive docx2json as
    Latin letters, so `1S+g(p,p-s*,s*)` in cas/json is really
    `1 Sigma+_g (pi, pi->sigma*, sigma*)`.

Superscript/subscript runs are also load-bearing: `12A1` is `1 ^2 A_1`
(first doublet of A1 symmetry), not multiplicity twelve.  `cell()` returns
both a plain string and a markup string (`^{}` / `_{}`), so a state label
can be parsed without guessing which digits were raised.

The docx is the curated source (cas/README.md); the json copies are used
only as a cross-check.
"""
import re
import zipfile

# Adobe Symbol font, ASCII code point -> the glyph it actually draws.
# Covers what these tables use; anything outside is left as an escape
# rather than silently guessed at.
SYMBOL_MAP = {
    0x61: "α", 0x62: "β", 0x64: "δ", 0x65: "ε",
    0x66: "φ", 0x67: "γ", 0x6C: "λ", 0x6D: "μ",
    0x6E: "ν", 0x70: "π", 0x73: "σ", 0x74: "τ",
    0x77: "ω",
    0x44: "Δ", 0x46: "Φ", 0x47: "Γ", 0x4C: "Λ",
    0x50: "Π", 0x51: "Θ", 0x53: "Σ", 0x57: "Ω",
    0x58: "Ξ", 0x59: "Ψ",
    0xAE: "→", 0xAC: "←",
}

QUOTE_MAP = {"‘": "'", "’": "'", "“": '"', "”": '"',
             "–": "-", "—": "-", "−": "-"}

_RUN_RE = re.compile(r"<w:r(?:\s[^>]*)?>(.*?)</w:r>", re.S)
_RPR_RE = re.compile(r"<w:rPr>(.*?)</w:rPr>", re.S)
_TEXT_RE = re.compile(r"<w:t(?:\s[^>]*)?>(.*?)</w:t>|<w:sym\s[^>]*?w:char=\"([0-9A-Fa-f]{4})\"[^>]*/>|<w:tab\s*/>", re.S)


def _unescape(s):
    return (s.replace("&lt;", "<").replace("&gt;", ">")
             .replace("&quot;", '"').replace("&apos;", "'").replace("&amp;", "&"))


def _sym(code):
    if code in SYMBOL_MAP:
        return SYMBOL_MAP[code]
    # Digits and punctuation are drawn the same in the Symbol font as in a
    # text font, so passing them through is exact.  An unmapped *letter*
    # would be a Greek glyph we have no mapping for -- leave it visible as
    # an escape rather than silently emitting the wrong Latin letter.
    ch = chr(code)
    if 0x20 <= code < 0x7F and not ch.isalpha():
        return ch
    return "\\u%04x" % (0xF000 + code)


def _map_symbol_font(txt):
    return "".join(_sym(ord(c)) if ord(c) < 0x100 and ord(c) in SYMBOL_MAP else c
                   for c in txt)


def _run_text(run_xml):
    """(plain, is_symbol_font, vert_align) for one <w:r>."""
    rpr = _RPR_RE.search(run_xml)
    rpr_xml = rpr.group(1) if rpr else ""
    is_sym = bool(re.search(r'<w:rFonts[^>]*w:ascii="Symbol"', rpr_xml))
    va = re.search(r'<w:vertAlign w:val="(\w+)"/>', rpr_xml)
    va = va.group(1) if va else ""
    out = []
    body = run_xml[rpr.end():] if rpr else run_xml
    for m in _TEXT_RE.finditer(body):
        if m.group(1) is not None:
            out.append(_unescape(m.group(1)))
        elif m.group(2) is not None:
            out.append(_sym(int(m.group(2), 16) & 0xFF))
        else:
            out.append(" ")
    txt = "".join(out)
    if is_sym:
        txt = _map_symbol_font(txt)
    # literal private-use Symbol characters, wherever they appear
    txt = "".join(_sym(ord(c) & 0xFF) if 0xF000 <= ord(c) <= 0xF0FF else c for c in txt)
    return txt, is_sym, va


def _fragment(node_xml, markup=False):
    parts = []
    for m in _RUN_RE.finditer(node_xml):
        txt, _is_sym, va = _run_text(m.group(1))
        if not txt:
            continue
        if markup and va == "superscript":
            txt = "^{%s}" % txt
        elif markup and va == "subscript":
            txt = "_{%s}" % txt
        parts.append(txt)
    return "".join(parts)


def normalise(txt):
    """ASCII-ise typographic punctuation and collapse whitespace.

    CLAUDE.md readback 3: a label from a reference and the same label as
    ORCA prints it can differ only in typographic vs ASCII punctuation --
    invisible on inspection, untouched by lowercasing.
    """
    for a, b in QUOTE_MAP.items():
        txt = txt.replace(a, b)
    return re.sub(r"\s+", " ", txt).strip()


def cell(node_xml):
    """(plain, markup) text of one <w:tc> / paragraph fragment."""
    return normalise(_fragment(node_xml, False)), normalise(_fragment(node_xml, True))


def read_tables(path, markup=False):
    """[[ [cell, ...], ... ], ...] -- one list of rows per w:tbl."""
    xml = zipfile.ZipFile(path).read("word/document.xml").decode("utf8")
    tables = []
    for tbl in re.findall(r"<w:tbl>.*?</w:tbl>", xml, re.S):
        rows = []
        for tr in re.findall(r"<w:tr[\s>].*?</w:tr>", tbl, re.S):
            cells = [cell(tc)[1 if markup else 0] for tc in re.findall(r"<w:tc>.*?</w:tc>", tr, re.S)]
            if cells:
                rows.append(cells)
        if rows:
            tables.append(rows)
    return tables


def document_xml(path):
    return zipfile.ZipFile(path).read("word/document.xml").decode("utf8")


def caption_before(xml, table_index):
    """Text between table_index-1 and table_index (or the document head)."""
    parts = xml.split("<w:tbl>")
    return normalise(_fragment(parts[table_index].split("</w:tbl>")[-1]))


def footnotes(path, markup=False):
    """Text after the final table -- the a/b/c notes under each table."""
    xml = document_xml(path)
    return normalise(_fragment(xml.rsplit("</w:tbl>", 1)[-1], markup))
