#!/usr/bin/env python3
"""Convert the QUEST paper and its SI to markdown, choosing the extraction
mode PER PAGE.

Neither pdftotext mode works for the whole document, and the failure is silent
in both directions:

  * the main paper is TWO-COLUMN, so `-layout` renders the two columns side by
    side and interleaves them line by line -- the prose becomes unreadable and,
    worse, still looks like prose;
  * plain extraction restores reading order for prose but destroys every table,
    scattering each cell onto its own line so the row structure is gone.

So each page is rendered both ways and the table-like one is kept where the
page holds a table. A page counts as tabular when several of its lines carry
four or more whitespace-separated numeric fields -- a property of the content,
not of a caption, so it also catches continuation pages whose "Table N." header
sits on the previous page.

Tables are emitted inside fenced blocks. That is deliberate: the columns in
this paper are ragged and multi-level (Table 2 has a three-deep header), and
forcing them into markdown pipe tables would silently misalign cells. A fenced
block preserves exactly what the PDF said and stays greppable, which is what
this file is for.

Usage:
    python qtools/pdf_to_md.py                 # convert both PDFs
    python qtools/pdf_to_md.py --check         # report only, write nothing
"""
from __future__ import annotations

import os
import re
import subprocess
import sys

QDBM = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
JOBS = [
    # The column count is stated per document rather than detected. A gutter
    # heuristic was tried and is NOT reliable here: it measures wide internal
    # whitespace, which tables also produce, and the SI is almost entirely
    # tables -- its non-table pages carry only nine long lines each, far too
    # little prose to measure. Both values below were verified by reading the
    # extracted output, which is the evidence a heuristic was standing in for.
    ("questdb/ct5c00975.pdf", "questdb/ct5c00975.md", True,
     "QUEST Database of Highly-Accurate Excitation Energies",
     "Loos, Boggio-Pasqua, Blondel, Lipparini, Jacquemin — "
     "J. Chem. Theory Comput. 2025, 21, 8010-8033"),
    ("questdb/ct5c00975_si_001.pdf", "questdb/ct5c00975_si_001.md", False,
     "QUEST Database — Supporting Information",
     "Extra data and analysis accompanying J. Chem. Theory Comput. 2025, 21, 8010-8033"),
]

NUMROW = re.compile(r"(?:(?<=\s)|^)-?\d+\.?\d*(?=\s|$)")


def pages(pdf: str) -> int:
    out = subprocess.run(["pdfinfo", pdf], capture_output=True, text=True).stdout
    m = re.search(r"Pages:\s+(\d+)", out)
    return int(m.group(1)) if m else 0


def extract(pdf: str, page: int, layout: bool) -> str:
    cmd = ["pdftotext"]
    if layout:
        cmd.append("-layout")
    cmd += ["-f", str(page), "-l", str(page), pdf, "-"]
    return subprocess.run(cmd, capture_output=True, text=True).stdout


def tabular(text: str) -> bool:
    """Does this page hold a table?

    Two signals, OR-ed, because either alone misses real tables:

      * a "Table N." caption;
      * numeric density -- lines carrying 3+ numeric fields.

    The threshold is 3, not 4, and the count is deliberately low (2 lines),
    because in a TWO-COLUMN paper a table occupies only half the page width and
    shares each rendered line with the prose beside it, which dilutes both
    measures. Judging by density alone at a stricter cut found only 2 of the 7
    pages that actually carry tables here.
    """
    if re.search(r"^\s*Table \d+\.", text, re.M):
        return True
    n = 0
    for ln in text.splitlines():
        if len(NUMROW.findall(ln)) >= 3 and len(ln.split()) >= 4:
            n += 1
    return n >= 2


def two_column(pdf: str, npages: int) -> bool:
    """Is this document typeset in two columns?

    Detected, not hardcoded, because the right extraction mode depends on it
    and the two documents here differ. On a two-column page the `-layout`
    rendering puts both columns on one line, so most text lines contain a wide
    internal whitespace gap with real text on BOTH sides. On a single-column
    page that pattern is rare.

    It matters beyond prose readability: in the single-column SI, plain
    extraction splits a heading's number from its title onto separate lines
    ("S1", "S1.1", "Detailed content per subset"), so heading detection finds
    nothing at all -- which is how the first conversion produced an SI with
    zero headings.
    """
    gap = re.compile(r"\S {6,}\S")
    hits = tot = 0
    # Measure the gutter on PROSE pages only. A table also produces wide
    # internal gaps, so including table pages makes any table-heavy document
    # look two-column -- which is exactly what happened to the SI, whose first
    # several pages are almost entirely tables.
    for pg in range(2, min(npages, 14) + 1):
        lay = extract(pdf, pg, True)
        if tabular(lay):
            continue
        for ln in lay.splitlines():
            if len(ln.strip()) > 40:
                tot += 1
                if gap.search(ln):
                    hits += 1
        if tot > 120:
            break
    return tot > 0 and hits / float(tot) > 0.45


def clean(text: str) -> str:
    """Drop the per-page journal furniture that repeats on every page."""
    out = []
    for ln in text.splitlines():
        s = ln.strip()
        if not s:
            out.append("")
            continue
        if s in ("pubs.acs.org/JCTC", "Article") or re.fullmatch(r"S?\d{1,4}", s):
            continue
        if s.startswith("Downloaded from pubs."):
            continue
        if "https://doi.org/10.1021/acs.jctc" in s:
            continue
        out.append(ln.rstrip())
    return "\n".join(out)


HEAD = re.compile(r"^\s*((?:\d+\.){1,3}\s*[A-Z][A-Za-z].{0,70}|"
                  r"S\d+(?:\.\d+)*\s+[A-Z].{0,70})\s*$")


def mark_headings(text: str) -> str:
    out = []
    for ln in text.splitlines():
        m = HEAD.match(ln)
        if m:
            t = m.group(1).strip()
            depth = t.split()[0].rstrip(".").count(".") + 2
            out.append("\n%s %s\n" % ("#" * min(depth, 6), t))
        else:
            out.append(ln)
    return "\n".join(out)


def convert(pdf_rel: str, md_rel: str, twocol: bool, title: str, sub: str, check: bool):
    pdf = os.path.join(QDBM, pdf_rel)
    if not os.path.exists(pdf):
        print("%s: missing" % pdf_rel)
        return
    n = pages(pdf)
    body, ntab = [], 0
    for p in range(1, n + 1):
        lay = extract(pdf, p, True)
        # Every page gets its READING-ORDER prose. A page holding a table ALSO
        # gets the verbatim column layout appended. They overlap, and that is
        # the point: on a two-column page the table shares rendered lines with
        # the prose beside it, so neither rendering alone is both readable and
        # correct. Emitting only the layout version would bury the prose in a
        # code block; emitting only the prose would destroy the table silently.
        istab = tabular(lay)
        if istab:
            ntab += 1
        if not twocol:
            # Single-column: the layout rendering IS the correct reading order,
            # so use it directly. A table page must still be FENCED -- markdown
            # collapses runs of spaces when rendered, which would silently
            # destroy the column alignment that is the only thing holding these
            # tables together.
            txt = clean(lay).strip("\n")
            body.append("\n<!-- page %d%s -->\n\n%s\n"
                        % (p, " (table page)" if istab else "",
                           ("```\n%s\n```" % txt) if istab else mark_headings(txt)))
        else:
            body.append("\n<!-- page %d -->\n\n%s\n"
                        % (p, mark_headings(clean(extract(pdf, p, False))).strip("\n")))
            if istab:
                body.append("\n<!-- page %d, verbatim column layout (tables) -->\n\n"
                            "```\n%s\n```\n" % (p, clean(lay).strip("\n")))
    md = ("# %s\n\n*%s*\n\n"
          "> Converted from `%s` with `pdftotext`. Prose pages are extracted in\n"
          "> reading order. Pages holding a table ALSO carry a fenced block with\n"
          "> that page in verbatim column layout, since on a two-column page the\n"
          "> table shares rendered lines with the prose beside it and neither\n"
          "> rendering alone is both readable and correct. Tables are left as\n"
          "> fenced text rather than markdown pipe tables: the headers here are\n"
          "> multi-level and ragged, and pipe tables would misalign cells without\n"
          "> saying so. %d of %d pages carry a table. The PDF remains the\n"
          "> authority for anything ambiguous.\n"
          % (title, sub, os.path.basename(pdf_rel), ntab, n)
          + "\n".join(body) + "\n")
    print("%-32s %3d pages, %s, %d with tables -> %s"
          % (os.path.basename(pdf_rel), n,
             "two-column" if twocol else "single-column", ntab, md_rel))
    if not check:
        open(os.path.join(QDBM, md_rel), "w").write(md)
    return md


if __name__ == "__main__":
    chk = "--check" in sys.argv
    for a in JOBS:
        convert(*a, check=chk)
