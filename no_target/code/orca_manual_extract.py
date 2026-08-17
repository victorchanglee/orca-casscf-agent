"""Extract the ORCA manual PDFs in manual/orca/ to greppable text.

The agent consults these when it wants a CASSCF/NEVPT2 keyword or block that
isn't already in templates/orca_casscf.inp.j2 — ORCA syntax is verified
against the manual, never guessed (see "ORCA manual" in CLAUDE.md).

Output goes to manual/orca/text/<pdf stem>.txt with an <<<PAGE N>>> marker
per page, so a grep hit can be traced back to the PDF page. Control
characters that make grep treat the file as binary are stripped.

Needs pypdf. The data-mining project's venv has it:
    ../claude-casscf-data_mining/code/.venv/bin/python code/orca_manual_extract.py
"""

from __future__ import annotations

import re
import sys
from pathlib import Path

from pypdf import PdfReader

BASE_DIR = Path(__file__).resolve().parents[1]
MANUAL_DIR = BASE_DIR / "manual" / "orca"
TEXT_DIR = MANUAL_DIR / "text"

# Everything below 0x20 except \n and \t; plus DEL. These are what make
# grep classify the output as binary and silently return nothing.
CONTROL_RE = re.compile(r"[\x00-\x08\x0b-\x1f\x7f]")


def extract(pdf_path: Path) -> Path:
    reader = PdfReader(pdf_path)
    parts = []
    for i, page in enumerate(reader.pages, start=1):
        parts.append(f"<<<PAGE {i}>>>")
        parts.append(CONTROL_RE.sub("", page.extract_text() or ""))
    out_path = TEXT_DIR / (pdf_path.stem + ".txt")
    out_path.write_text("\n".join(parts) + "\n", encoding="utf-8")
    return out_path


def main() -> int:
    pdfs = sorted(MANUAL_DIR.glob("*.pdf"))
    if not pdfs:
        print(f"no PDFs found in {MANUAL_DIR}", file=sys.stderr)
        return 1
    TEXT_DIR.mkdir(exist_ok=True)
    for pdf in pdfs:
        out = extract(pdf)
        size_kb = out.stat().st_size // 1024
        print(f"{out.relative_to(BASE_DIR)}  ({size_kb} KB)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
