"""Classify MCRPA states as valence or diffuse, by CARRIER (CLAUDE.md rule G).

ONE module, reused across molecules. CLAUDE.md: "Never write a fresh
scoring/comparison script for a checkpoint without running it against at least one
known-correct and one known-wrong case first ... Reuse and extend one scoring
module across checkpoints rather than rewriting it -- the rewrite is where the bug
gets reintroduced." This file exists because that had already happened: the same
classification was written inline three times (acetaldehyde, acetone, acrolein) and
the third one silently returned 0.00000 for every A/I->V amplitude.

THE BUG THIS MODULE IS BUILT AROUND. ORCA prints MCRPA excitation-vector lines with
a leading tag that depends on which eigenvalue problem was solved:

    full RPA (TDA false):   "   (+) A   4 (  17) -> V   6 (  24) :   1.79435 ..."
                            "   (-) I   0 (  11) -> A   0 (  39) :   0.05738 ..."
    TDA      (TDA true):    "   ( ) A   4 (  16) -> V  46 (  63) :   0.01272 ..."

Full RPA has excitation and de-excitation halves, tagged (+) and (-). TDA drops the
B block, so there is only one half and the tag is BLANK. An inline parser written
against the full-RPA output matched `\\(\\+\\)` and therefore matched nothing at all
on a TDA run -- reporting every state as carrying zero A/I->V amplitude, i.e. "no
diffuse states anywhere", which for rule G is the worst available false negative.

It was caught only because the discriminating quantity came out uniformly zero,
which is a result that CAN fail -- CLAUDE.md's "never accept a calculation on a
sanity check that cannot fail", applied to a parser instead of a calculation.

Rule G's criterion, implemented here: a state whose amplitude sits in the
inactive->virtual / active->virtual blocks with CI weight ~ 0 is diffuse; one
carried by the CI vector is valence. MCRPA energies are NOT used as answers (they
run systematically ~+0.5 eV high); only the carrier is read.

Usage:
    python mcrpa_classify.py <mcrpa_out> [<mcrpa_out> ...]
    python mcrpa_classify.py --self-test
"""

from __future__ import annotations

import re
import sys
from pathlib import Path

# The tag is (+), (-) or blank -- see the module docstring. Matching only (+) is
# the bug this module exists to prevent, so the tag is deliberately permissive and
# the self-test pins BOTH formats.
AV_RE = re.compile(
    r"^\s*\([-+ ]\)\s+([AI])\s+\d+\s*\(\s*\d+\)\s*->\s*V\s+\d+\s*\(\s*\d+\)\s*:\s+([\d.]+)"
)
CI_RE = re.compile(r"^\s*\([-+ ]\)\s+CI\s+([\d.]+)\s+\[")
STATE_RE = re.compile(r"^STATE\s+(\d+)\s+\d+\w+\s+:\s+E=\s+\S+\s+au\s+(-?[\d.]+)\s+eV")

CI_CARRIED_MIN = 0.10   # max CI weight at/above this -> the CI vector carries it
AV_CARRIED_MIN = 0.10   # max A/I->V amplitude at/above this -> a virtual carries it


def parse(path: Path):
    """Return [(state, eV, max_ci_weight, max_av_amplitude), ...] for one run.

    Only the first (excitation-vector) listing is read; the NTO section repeats the
    state headers and would otherwise double-count.
    """
    lines = Path(path).read_text(errors="replace").splitlines()
    end = len(lines)
    for i, l in enumerate(lines):
        if "NATURAL TRANSITION ORBITALS" in l:
            end = i
            break

    out, cur, ev, ci, av = [], None, 0.0, 0.0, 0.0
    for l in lines[:end]:
        m = STATE_RE.match(l)
        if m:
            if cur is not None:
                out.append((cur, ev, ci, av))
            cur, ev, ci, av = int(m.group(1)), float(m.group(2)), 0.0, 0.0
            continue
        if cur is None:
            continue
        m = CI_RE.match(l)
        if m:
            ci = max(ci, float(m.group(1)))
            continue
        m = AV_RE.match(l)
        if m:
            av = max(av, float(m.group(2)))
    if cur is not None:
        out.append((cur, ev, ci, av))
    return out


def classify(ci: float, av: float) -> str:
    if ci >= CI_CARRIED_MIN:
        return "VALENCE (CI-carried)"
    if av >= AV_CARRIED_MIN:
        return "DIFFUSE (A/I->V carried)"
    return "weak/mixed"


def report(path: Path) -> list:
    rows = parse(path)
    neg = [(s, e) for s, e, _, _ in rows if e < -1e-6]
    if neg:
        raise SystemExit(
            f"{path.name}: REFUSING TO CLASSIFY -- {len(neg)} state(s) have NEGATIVE excitation "
            f"energies (lowest {min(e for _, e in neg):.3f} eV). A negative MCRPA/TD-CASSCF "
            f"eigenvalue means the CASSCF reference is a SADDLE POINT, not a minimum, so every "
            f"energy and every carrier assignment in this run is meaningless. Fix the reference "
            f"(check for 'Active Space composition changed' warnings) and re-run; do NOT read the "
            f"positive states as if they were valid.")
    if not rows:
        raise SystemExit(f"{path}: no MCRPA states parsed -- refusing to report nothing as 'none found'")
    if all(av == 0.0 for _, _, _, av in rows):
        print(f"WARNING {path.name}: EVERY A/I->V amplitude is exactly 0.0 -- that is the "
              f"signature of a tag-format parse failure, not a physical result. Check the raw "
              f"output before believing any 'no diffuse states' conclusion.", file=sys.stderr)
    print(f"{path.name}")
    print(f"{'st':>3} {'E/eV':>7} {'maxCIwt':>8} {'max(A/I->V)':>11}  reading")
    for s, e, c, a in rows:
        print(f"{s:3d} {e:7.3f} {c:8.5f} {a:11.5f}  {classify(c, a)}")
    return rows


def _self_test() -> None:
    """One known-correct and one known-wrong case, per CLAUDE.md.

    KNOWN-CORRECT: a full-RPA line, tag (+), must parse and classify as diffuse.
    KNOWN-WRONG (the bug): the SAME content with a TDA blank tag must ALSO parse.
    A parser that handles only the first is exactly the failure this module exists
    to prevent, so the test would catch a regression to it.
    """
    import tempfile

    rpa = (
        "STATE    2 1A  :  E=   0.267025 au      7.266 eV    58605.1 cm**-1\n"
        "\n"
        "   (+) A   4 (  17) -> V   6 (  24) :      1.79435 (c= -1.33953363)\n"
        "   (-) I   0 (  11) -> A   0 (  39) :      0.05738 (c=  0.23954155)\n"
        "\n"
        "   (+) CI                                  0.01899 [    38]: 21210\n"
    )
    tda = (
        "STATE    2 1A  :  E=   7.859000 au      7.859 eV    63386.8 cm**-1\n"
        "\n"
        "   ( ) A   4 (  16) -> V  46 (  63) :      1.79435 (c= -1.33953363)\n"
        "\n"
        "   ( ) CI                                  0.01899 [    43]: 22110\n"
    )
    valence_tda = (
        "STATE    1 1A  :  E=   4.379000 au      4.379 eV    35000.0 cm**-1\n"
        "\n"
        "   ( ) A   2 (  14) -> V  16 (  33) :      0.01274 (c=  0.11288701)\n"
        "\n"
        "   ( ) CI                                  0.68830 [    43]: 22110\n"
    )
    cases = [
        ("full-RPA (+) tag, diffuse", rpa, 1.79435, "DIFFUSE (A/I->V carried)"),
        ("TDA blank tag, diffuse", tda, 1.79435, "DIFFUSE (A/I->V carried)"),
        ("TDA blank tag, valence", valence_tda, 0.01274, "VALENCE (CI-carried)"),
    ]
    for name, text, want_av, want_class in cases:
        with tempfile.NamedTemporaryFile("w", suffix=".out", delete=False) as fh:
            fh.write(text)
            p = Path(fh.name)
        rows = parse(p)
        p.unlink()
        assert len(rows) == 1, f"{name}: parsed {len(rows)} states, expected 1"
        _, _, ci, av = rows[0]
        assert abs(av - want_av) < 1e-9, f"{name}: max A/I->V = {av}, expected {want_av}"
        got = classify(ci, av)
        assert got == want_class, f"{name}: classified {got!r}, expected {want_class!r}"
    # KNOWN-WRONG #4: a NEGATIVE excitation energy means the CASSCF reference is a saddle
    # point, not a minimum. It must parse (so it can be seen) and must then be refused.
    # Before this case existed the regex required [\d.]+ and silently DROPPED negative
    # states, reporting the remaining positive ones as a clean result -- which is how a
    # meaningless BeH probe nearly passed as evidence.
    unstable = (
        "STATE    1 2A  :  E=  -0.222381 au     -6.051 eV   -48806.9 cm**-1\n"
        "\n"
        "   ( ) A   2 (   3) -> V   0 (   6) :      0.61438 (c=  0.78382)\n"
        "\n"
        "   ( ) CI                                  0.02753 [     4]: 21000\n"
    )
    with tempfile.NamedTemporaryFile("w", suffix=".out", delete=False) as fh:
        fh.write(unstable); pu = Path(fh.name)
    rows_u = parse(pu)
    assert len(rows_u) == 1, f"negative-energy state must PARSE, got {len(rows_u)} rows"
    assert abs(rows_u[0][1] + 6.051) < 1e-9, f"negative energy misparsed as {rows_u[0][1]}"
    try:
        report(pu); raise AssertionError("report() must REFUSE on a negative excitation energy")
    except SystemExit as e:
        assert "REFUSING TO CLASSIFY" in str(e), f"wrong refusal message: {e}"
    finally:
        pu.unlink()

    print("SELF-TEST PASSED (full-RPA tag, TDA blank tag, TDA valence, and a refused unstable reference)")


if __name__ == "__main__":
    args = sys.argv[1:]
    if not args or "--self-test" in args:
        _self_test()
        args = [a for a in args if a != "--self-test"]
    for a in args:
        report(Path(a))
