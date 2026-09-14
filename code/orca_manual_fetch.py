"""Fetch the HTML ORCA manual chapters in manual/orca/text/ as greppable text.

The HTML analogue of orca_manual_extract.py (which handles the PDF copies).
The agent greps the output to verify keyword syntax before putting an option
in an input file -- ORCA syntax is verified against the manual, never guessed
(see "ORCA manual" in CLAUDE.md).

Output goes to manual/orca/text/<chapter>.txt with a <<<SECTION n.n.n>>>
marker at each heading, so a grep hit can be cited by section number the way
CLAUDE.md requires. Input examples (<pre> blocks) are kept verbatim and
fenced with <<<INPUT>>> / <<<END INPUT>>>, since those are the syntax the
agent copies from.

Run after adding a URL to CHAPTERS, or to refresh against a new ORCA release:
    python code/orca_manual_fetch.py

TLS note: the manual host serves a valid certificate but omits its
intermediate, so a default-context fetch fails with
"unable to get local issuer certificate". Rather than disable verification,
this fetches the intermediate named in the leaf's AIA extension and retries
with it -- the chain still has to validate against the system/certifi roots.
"""

from __future__ import annotations

import re
import ssl
import sys
import urllib.error
import urllib.parse
import urllib.request
from html.parser import HTMLParser
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parents[1]
TEXT_DIR = BASE_DIR / "manual" / "orca" / "text"

MANUAL_BASE = "https://orca-manual.mpi-muelheim.mpg.de/contents"

# Output file stem -> page path under MANUAL_BASE.
#
# Two groups. The modelchemistries pages cover the CASSCF family the agent
# chooses between; the essentialelements pages cover the machinery every
# input needs regardless of method (input format, geometry, basis sets, SCF
# convergence, RI, grids, parallelism, relativistic treatment). The second
# group is what grounds the keywords on the `!` simple-input line -- without
# it, things like SlowConv, DEFGRID2 and the basis name are unverifiable.
# Short label -> page path. The chapter NUMBER is not written here: it is
# read back from the page's own top heading (see _section_number), so a
# renumbering in a future ORCA release shows up in the filenames instead of
# silently making these labels lie.
CHAPTERS = {
    # Model chemistries -- the methods the agent chooses between.
    "CASSCF and RAS-ORMAS": "modelchemistries/CASSCF.html",
    "ICE-CI": "modelchemistries/iceci.html",
    "DMRG": "modelchemistries/dmrg.html",
    "NEVPT2": "modelchemistries/NEVPT2.html",
    "CASPT2": "modelchemistries/caspt2.html",
    "CASDFT": "modelchemistries/casdft.html",
    "MRCI": "modelchemistries/mrci.html",
    # Essential elements -- the machinery every input needs regardless of
    # method. This is what grounds the keywords on the `!` simple-input line.
    "Input format": "essentialelements/input.html",
    # Section 2.21. Added because NEVPT2 3.16 points here for "a complete
    # description of the frozen core options" and the option list was NOT in
    # the fetched set -- so a "the nine-core column is unreachable" finding on
    # ScH would have rested on an incomplete search rather than on the manual.
    "Frozen core": "essentialelements/frozencore.html",
    "Coordinates": "essentialelements/coordinates.html",
    "Basics": "essentialelements/basics.html",
    "Parallel": "essentialelements/parallel.html",
    "SCF": "essentialelements/scf.html",
    "Basis sets": "essentialelements/basisset.html",
    "RI approximations": "essentialelements/RI.html",
    "Numerical integration": "essentialelements/numericalintegration.html",
    "Relativistic": "essentialelements/relativistic.html",
    # 2.20 -- the authoritative section for GuessMode CMatrix/FMatrix, MORead
    # restart behaviour and 2.20.7 rotate MOs. Added 2026-08-22: conclusions about
    # all three had been drawn from incidental mentions in 2.6 SCF because this
    # chapter was absent.
    "Initial guess and restart": "essentialelements/initialguess.html",
    # 2.19 -- point-group detection, symmetry-adapted orbitals, and what UseSym
    # actually does to the geometry and the wavefunction. Added 2026-08-22.
    "Symmetry": "essentialelements/symmetry.html",
    # MP2 -- the natural-orbital guess construction this project relies on for
    # per-irrep active spaces lives here. Added 2026-08-22.
    "MP2": "modelchemistries/MP2.html",
    # MCRPA -- rule G's probe for locating Rydberg acceptor orbitals is CASSCF
    # linear response, documented here. Added 2026-08-23; previously only a
    # legacy ORCA 6.0 PDF of this chapter was on disk with no extracted text.
    "Excited States via MCRPA": "spectroscopyproperties/mcrpa.html",
    # 5.1 -- the Loewdin reduced orbital populations rule D reads, and the
    # %output print flags that switch them on. Added 2026-08-26; the flag
    # spellings had until now been taken from incidental mentions elsewhere.
    "Population Analysis": "spectroscopyproperties/population.html",
    # 5.2 -- NBO/NPA, an orbital-composition route independent of the Loewdin
    # partitioning rule D's checks currently rely on. Added 2026-08-26.
    "Natural Bond Orbital (NBO) Analysis": "spectroscopyproperties/nbo.html",
    # 3.1 -- wavefunction types, and specifically 3.1.3 "UNO, UCO and QROs
    # input", the ! UNO / ! UCO keywords and the .uno/.uco files they write.
    # Added 2026-09-09: 2.6 SCF forward-references this section by name and
    # the chapter was absent, so a grep for the UNO input syntax came back
    # empty from a set that never contained it. Wanted for the high-spin UHF
    # natural-orbital guess (Bao & Truhlar, JCTC 2019, 15, 5308) -- a guess
    # ordering distinct from every one this project has tried, all of which
    # are ground-spin-state.
    "Wavefunction types (RHF, UHF, ROKS)": "modelchemistries/hftype.html",
}

MANUAL_VERSION = "ORCA 6.1"


def _ssl_context() -> ssl.SSLContext:
    """Default trust roots, falling back to certifi's bundle when the system has none.

    Order matters and used to be the other way round: certifi ships with the
    interpreter, so a conda install pinned years ago carries a years-old root
    set, while the system store is patched by the distro. On this cluster the
    2021 conda certifi rejects the manual host outright and the system bundle
    accepts it, so the system store is tried first and certifi is only the
    fallback for an interpreter that has no store at all.
    """
    ctx = ssl.create_default_context()
    if ctx.cert_store_stats()["x509_ca"]:
        return ctx
    try:
        import certifi
    except ImportError:
        return ctx
    return ssl.create_default_context(cafile=certifi.where())


def _aia_intermediate_url(host: str, port: int = 443) -> str | None:
    """The CA-Issuers URI from the server leaf certificate's AIA extension."""
    try:
        pem = ssl.get_server_certificate((host, port))
    except OSError:
        return None
    # ssl has no AIA parser; the URI is plain text in the DER-encoded extension.
    der = ssl.PEM_cert_to_DER_cert(pem)
    match = re.search(rb"http://[^\x00-\x20\"'<>]+?\.(?:cer|crt|der)", der)
    return match.group(0).decode() if match else None


def _fetch(url: str) -> str:
    ctx = _ssl_context()
    try:
        return urllib.request.urlopen(url, context=ctx, timeout=60).read().decode("utf-8", "replace")
    except urllib.error.URLError as exc:
        # OpenSSL words the missing-intermediate failure two ways depending on
        # build and trust store ("unable to get local issuer certificate" and
        # plain "unable to get issuer certificate"); both mean the same gap and
        # both are repaired below.
        if "unable to get" not in str(exc) or "issuer certificate" not in str(exc):
            raise
    # Server omitted its intermediate: supply it from the leaf's AIA, then
    # verify normally. A tampered chain still fails here -- the intermediate
    # itself must chain to a trusted root.
    host = urllib.parse.urlparse(url).hostname
    aia = _aia_intermediate_url(host)
    if not aia:
        raise RuntimeError(f"{host}: incomplete cert chain and no AIA issuer URI to repair it")
    der = urllib.request.urlopen(aia, timeout=60).read()
    ctx = _ssl_context()
    ctx.load_verify_locations(cadata=ssl.DER_cert_to_PEM_cert(der))
    return urllib.request.urlopen(url, context=ctx, timeout=60).read().decode("utf-8", "replace")


class _ArticleToText(HTMLParser):
    """Flatten the chapter's <article> body to text.

    Keeps only the article (dropping site nav, sidebar and footer), marks each
    heading with its section number, and preserves <pre> input examples
    verbatim -- those are the syntax the agent copies, so reflowing them would
    defeat the purpose.
    """

    SKIP = {"script", "style", "nav", "footer", "header"}
    BLOCK = {"p", "div", "li", "tr", "br", "table", "section", "h1", "h2", "h3", "h4", "h5"}

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.out: list[str] = []
        self.depth = 0          # >0 once inside <article>
        self.skip_depth = 0
        self.in_pre = False
        self.in_heading = False
        self.heading: list[str] = []

    def handle_starttag(self, tag, attrs):
        if self.skip_depth:
            if tag in self.SKIP:
                self.skip_depth += 1
            return
        if tag in self.SKIP:
            self.skip_depth = 1
            return
        if tag == "article":
            self.depth += 1
            return
        if not self.depth:
            return
        if tag == "pre":
            self.in_pre = True
            self.out.append("\n<<<INPUT>>>\n")
        elif tag in ("h1", "h2", "h3", "h4", "h5"):
            self.in_heading = True
            self.heading = []
        elif tag in self.BLOCK and not self.in_pre:
            self.out.append("\n")

    def handle_endtag(self, tag):
        if self.skip_depth:
            if tag in self.SKIP:
                self.skip_depth -= 1
            return
        if tag == "article":
            self.depth = max(0, self.depth - 1)
            return
        if not self.depth:
            return
        if tag == "pre":
            self.in_pre = False
            self.out.append("\n<<<END INPUT>>>\n")
        elif tag in ("h1", "h2", "h3", "h4", "h5"):
            self.in_heading = False
            title = re.sub(r"\s+", " ", "".join(self.heading)).strip().rstrip("#").strip()
            if title:
                num = re.match(r"^(\d+(?:\.\d+)+)\.?\s+(.*)$", title)
                if num:
                    self.out.append(f"\n\n<<<SECTION {num.group(1)}>>> {num.group(2)}\n")
                else:
                    self.out.append(f"\n\n<<<SECTION>>> {title}\n")

    def handle_data(self, data):
        if self.skip_depth or not self.depth:
            return
        if self.in_heading:
            self.heading.append(data)
        elif self.in_pre:
            self.out.append(data)
        else:
            self.out.append(data)

    def text(self) -> str:
        raw = "".join(self.out)
        # Collapse runs of blank lines outside input blocks; leave the blocks alone.
        parts = re.split(r"(<<<INPUT>>>.*?<<<END INPUT>>>)", raw, flags=re.S)
        for i, part in enumerate(parts):
            if part.startswith("<<<INPUT>>>"):
                continue
            part = re.sub(r"[ \t]+", " ", part)
            part = re.sub(r" *\n *", "\n", part)
            part = re.sub(r"\n{3,}", "\n\n", part)
            parts[i] = part
        return "".join(parts).strip() + "\n"


# Control characters make grep treat the file as binary and silently return
# nothing. Everything below 0x20 except \n and \t, plus DEL.
CONTROL_RE = re.compile(r"[\x00-\x08\x0b-\x1f\x7f]")


def convert(page_html: str, source_url: str) -> str:
    parser = _ArticleToText()
    parser.feed(page_html)
    body = CONTROL_RE.sub("", parser.text())
    return f"<<<SOURCE {source_url}>>>\n\n{body}"


def _section_number(text: str) -> str | None:
    """The chapter's own number, from the first <<<SECTION n...>>> marker."""
    match = re.search(r"<<<SECTION ([\d.]+)>>>", text)
    return match.group(1).rstrip(".") if match else None


def main() -> int:
    TEXT_DIR.mkdir(parents=True, exist_ok=True)
    written: list[Path] = []
    for label, page in CHAPTERS.items():
        url = f"{MANUAL_BASE}/{page}"
        print(f"fetching {url}")
        text = convert(_fetch(url), url)
        number = _section_number(text)
        stem = f"{number} {label} ({MANUAL_VERSION})" if number else f"{label} ({MANUAL_VERSION})"
        out = TEXT_DIR / f"{stem}.txt"
        out.write_text(text, encoding="utf-8")
        written.append(out)
        print(f"  -> {out.name}  ({len(text.splitlines())} lines)")

    # Chapters renumber between ORCA releases, which would otherwise leave the
    # old number behind as a stale duplicate next to the new one.
    stale = [
        p
        for p in TEXT_DIR.glob(f"*({MANUAL_VERSION}).txt")
        if p not in written
    ]
    for path in stale:
        print(f"removing superseded {path.name}")
        path.unlink()
    return 0


if __name__ == "__main__":
    sys.exit(main())
