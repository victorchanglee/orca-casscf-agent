"""Run `casscf_agent propose` with denylisted rows REDACTED BEFORE THEY ARE PRINTED.

WHY THIS EXISTS. `propose` prints every candidate row's full content -- entry_id,
active space, orbital description, protocol, citation -- in one block. The
isolation rule for this arm says a row traceable to the reference benchmark must
not ground a decision here, and the practice fix recorded after the furan leak was
"check the denylist BEFORE printing a row's content."

That fix cannot work. By the time `propose` has returned, every row is already on
screen. It failed exactly as predicted on methylenecyclopropene (2026-08-30),
where [W7128057212-j] -- CAS(4,5), "valence pi/pi*" -- was read before it could be
gated, the second such leak in this arm. A rule that depends on checking a thing
after it has already been shown to you is not a control. This is.

So the gate moves in front of the output: propose's stdout is captured, split into
per-entry blocks, and any block whose entry_id is on the denylist is replaced by a
redaction notice naming ONLY the entry_id. The count of redacted rows is reported,
because a silently shrinking candidate list would be its own failure -- if every
analogue for a molecule is denylisted, that is a finding (chemical-intuition
fallback), not an empty screen.

THE DENYLIST FILE IS TAB-SEPARATED: `entry_id \t doi \t compound_name`. An earlier
check here used `grep -qx "$id"`, which requires the bare id to be the WHOLE line
and therefore matched nothing, returning "ok" for every id including denylisted
ones -- a check that could not fail. Parse by field, never by whole-line match.

Usage:
  python tools/propose_safe.py --mol-id furan [--name formaldehyde ...]
  python tools/propose_safe.py --self-test
"""
from __future__ import annotations

import re
import subprocess
import sys
from pathlib import Path

BASE = Path("/anvil/projects/x-phy250069/Claude/decision")
DENYLIST = BASE / "logs" / "benchmark_traceable_entry_ids.txt"
PY = "/apps/spack/anvil/apps/python/3.9.5-gcc-11.2.0-vtey2yv/bin/python3"

# A block starts at a line whose first non-space character is '[' followed by an
# entry_id. Everything up to the next such line (or the trailing advice) belongs
# to it.
ENTRY_RE = re.compile(r"^\[(W\d+-[A-Za-z0-9]+)\]")


def load_denylist(path: Path = DENYLIST) -> set:
    """Entry ids traceable to the reference benchmark. Field 1 of a TAB-separated file."""
    if not path.exists():
        raise SystemExit(
            f"denylist not found at {path} -- refusing to run propose without it. "
            "An absent denylist and an empty denylist are indistinguishable downstream, "
            "and the empty one silently passes every row.")
    ids = set()
    for line in path.read_text().splitlines():
        if not line.startswith("W"):
            continue          # comment / header lines
        ids.add(line.split("\t")[0].strip())
    if not ids:
        raise SystemExit(f"denylist at {path} parsed to ZERO ids -- refusing to run.")
    return ids


def redact(text: str, deny: set):
    """Replace each denylisted entry's block with a notice. Returns (text, redacted_ids)."""
    out, redacted = [], []
    blocks, cur, cur_id = [], [], None
    for line in text.splitlines():
        m = ENTRY_RE.match(line)
        if m:
            blocks.append((cur_id, cur))
            cur_id, cur = m.group(1), [line]
        else:
            cur.append(line)
    blocks.append((cur_id, cur))

    for eid, lines in blocks:
        if eid is not None and eid in deny:
            redacted.append(eid)
            out.append(f"[{eid}]  ** REDACTED: denylisted (traceable to the reference "
                        f"benchmark). Not shown, not usable to ground a decision here. **")
            out.append("")
        else:
            out.extend(lines)
    return "\n".join(out), redacted


def main(argv):
    if argv and argv[0] == "--self-test":
        # One KNOWN-FAIL and one KNOWN-PASS case, per CLAUDE.md: a scoring/filter
        # script is not trusted until it has been shown to separate two cases whose
        # answer is already known. Both are real ids from the methylenecyclopropene
        # query that motivated this file.
        deny = {"W7128057212-j"}
        sample = (
            "[W7128057212-j] methylenecyclopropene\n"
            "    active space : CAS(4,5)\n"
            "    orbitals : valence pi/pi*\n"
            "\n"
            "[W1997799307-c] methylenecyclopropene\n"
            "    active space : CAS(4,4)\n"
            "    orbitals : pi/pi* manifolds\n")
        got, red = redact(sample, deny)
        ok = True
        c1 = "CAS(4,5)" not in got and "valence pi/pi*" not in got
        print(f"  {'ok ' if c1 else 'FAIL'} known-FAIL case: denylisted row's CONTENT is absent")
        c2 = red == ["W7128057212-j"]
        print(f"  {'ok ' if c2 else 'FAIL'} known-FAIL case: reported as redacted, got {red}")
        c3 = "CAS(4,4)" in got and "W1997799307-c" in got
        print(f"  {'ok ' if c3 else 'FAIL'} known-PASS case: admissible row survives intact")
        c4 = "W7128057212-j" in got     # the id itself must remain, so the leak is auditable
        print(f"  {'ok ' if c4 else 'FAIL'} the id itself is still shown (redaction must be visible)")
        ok = c1 and c2 and c3 and c4
        # and the real denylist must parse to a plausible size, not zero
        real = load_denylist()
        c5 = len(real) > 300 and "W7128057212-j" in real
        print(f"  {'ok ' if c5 else 'FAIL'} real denylist parses: {len(real)} ids, "
              f"contains the known-denylisted id")
        ok = ok and c5
        print("SELF-TEST", "PASSED" if ok else "FAILED")
        return 0 if ok else 1

    deny = load_denylist()
    proc = subprocess.run([PY, "-m", "casscf_agent", "propose"] + argv,
                          capture_output=True, text=True, cwd=str(BASE))
    text, redacted = redact(proc.stdout, deny)
    print(text)
    if proc.stderr.strip():
        print(proc.stderr, file=sys.stderr)
    print(f"\n[propose_safe] denylist: {len(deny)} ids; "
          f"{len(redacted)} row(s) redacted{': ' + ', '.join(redacted) if redacted else ''}")
    if redacted:
        print("[propose_safe] Those rows were NOT shown and may not ground a decision. "
              "If every analogue was redacted, that is the chemical-intuition fallback, "
              "not an empty result.")
    return proc.returncode


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
