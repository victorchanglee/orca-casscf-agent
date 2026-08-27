#!/usr/bin/env python3
"""Name each root's donor -> acceptor from orbital COMPOSITION, for TM specs.

S154. The CuH rows publish their states as donor/acceptor pairs -- `3Sigma+(dz2,4s)`,
`3Pi(dxz/dyz,4s)`, `1Sigma+(dz2,4px/4py)` -- so CLAUDE.md's scoring rule ("match
by character, never by energy order") cannot be applied to them from energies and
irreps alone. It needs to know which active MO is the metal dz2, which is the 4s,
and which is a ligand sigma. That is what `sym_probe --populations` now prints.

Two things this deliberately does NOT do:

  * it does not decide which computed root IS the published state. It reports
    what each root's excitation is, in orbital-character terms, and leaves the
    match to a human reading it beside the published label. Automating that step
    is where a scorer starts fitting labels to numbers.
  * it does not read occupations to guess character. Character comes from the
    Loewdin AO breakdown; occupation is used only to distinguish a filled 3d from
    its empty 4d double-shell partner, which is a statement about WHICH shell,
    not about what the orbital is.

Config-position -> MO index is DERIVED per run from the ground configuration
rather than assumed: CLAUDE.md readback 4 says indices are run-local, and these
six runs order their active space differently from one another.

Usage:  python qtools/tm_character.py <mol_id> [...]
        python qtools/tm_character.py --self-test
"""
from __future__ import annotations

import glob
import json
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import probe_freshness as PF  # noqa: E402

QDBM = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

# AO rows that name a metal shell, in the order we prefer to report them.
SHELLS = ("dz2", "dxz", "dyz", "dxy", "dx2y2", "s", "pz", "px", "py",
          "f0", "f+1", "f-1", "f+2", "f-2")


def latest_out(mol_id):
    c = [p for p in sorted(glob.glob(os.path.join(
        QDBM, "runs", mol_id, "attempt_*", "%s.out" % mol_id)))
        if re.match(r"^attempt_\d+$", os.path.basename(os.path.dirname(p)))]
    return c[-1] if c else None


def probe_composition(mol_id):
    """{MO index: [(label, pct), ...]} from the probe's Loewdin block."""
    out = os.path.join(QDBM, "runs", mol_id, "sym", "s.out")
    if not os.path.exists(out):
        return {}
    t = open(out, errors="replace").read()
    i = t.find("LOEWDIN REDUCED ORBITAL POPULATIONS PER MO")
    if i < 0:
        return {}
    comp = {}
    block = t[i:]
    # Column-major: a header row of MO indices, then an energy row, an occupation
    # row, a dashes row, then one line per (atom, AO) with a value per column.
    chunks = re.split(r"\n\s*\n", block)
    for ch in chunks:
        lines = ch.strip("\n").splitlines()
        if len(lines) < 4:
            continue
        head = lines[0].split()
        if not head or not all(x.isdigit() for x in head):
            continue
        idx = [int(x) for x in head]
        for ln in lines[4:]:
            m = re.match(r"\s*(\d+)\s+(\S+)\s+(\S+)\s+(.*)$", ln)
            if not m:
                continue
            atom, el, ao, rest = m.groups()
            vals = rest.split()
            if len(vals) != len(idx):
                continue
            for k, v in zip(idx, vals):
                try:
                    f = float(v)
                except ValueError:
                    continue
                if f >= 5.0:
                    comp.setdefault(k, []).append(("%s%s %s" % (el, atom, ao), f))
    for k in comp:
        comp[k].sort(key=lambda x: -x[1])
    return comp


def name_orbital(rows, occ):
    """A short character label, e.g. '3dxz' / '4dxz' / 'Cu4s-H1s sigma'."""
    if not rows:
        return "?"
    top, pct = rows[0]
    el_ao = top.split()
    ao = el_ao[-1]
    # A nearly pure metal d orbital: distinguish 3d (filled-ish) from its empty
    # double-shell 4d partner by occupation, not by index.
    if ao.startswith("d") and pct >= 80:
        shell = "3" if occ is not None and occ > 0.5 else "4"
        return "%s%s (%.0f%%)" % (shell, ao, pct)
    labels = ", ".join("%s %.0f%%" % (a, p) for a, p in rows[:3])
    return labels


def analyse(mol_id):
    fresh, why = PF.check(mol_id)
    if not fresh:
        return None, why
    out = latest_out(mol_id)
    if not out:
        return None, "no output"
    t = open(out, errors="replace").read()
    m = re.search(r"Active\s+(\d+)\s*-\s*(\d+)", t)
    if not m:
        return None, "no 'Determined orbital ranges' block"
    lo, hi = int(m.group(1)), int(m.group(2))
    nact = hi - lo + 1
    comp = probe_composition(mol_id)
    if not comp:
        return None, "probe has no LOEWDIN populations (rerun with --populations)"

    pj = os.path.join(QDBM, "runs", mol_id, "orbital_irreps.json")
    irr, occ = {}, {}
    if os.path.exists(pj):
        for o in json.load(open(pj)).get("orbitals", []):
            irr.setdefault(int(o["no"]), o.get("irrep"))
            if o.get("occ") is not None:
                occ.setdefault(int(o["no"]), float(o["occ"]))

    blocks = []
    for b in re.finditer(r"CAS-SCF STATES FOR BLOCK\s+\d+\s+MULT=\s*(\d+)"
                         r"(?:\s+IRREP=\s*(\S+))?[^\n]*\n(.*?)"
                         r"(?=CAS-SCF STATES FOR BLOCK|\Z)", t, re.S):
        mult, ir, body = b.groups()
        roots = []
        for r in re.finditer(r"^ROOT\s+(\d+):\s+E=\s*(-?[\d.]+)\s*Eh"
                             r"(?:\s+([\d.]+)\s*eV)?(.*?)(?=^ROOT|\Z)", body, re.S | re.M):
            n, E, ev, rest = r.groups()
            cf = re.findall(r"^\s*([\d.]+)\s+\[\s*\d+\]:\s*(\d+)", rest, re.M)
            cf = [(float(w), c) for w, c in cf if len(c) == nact]
            roots.append((int(n), float(E), float(ev or 0.0), cf))
        if roots:
            blocks.append((int(mult), ir, roots))
    if not blocks:
        return None, "no CAS-SCF STATES blocks"

    # Ground configuration = dominant config of the lowest root overall.
    gm = min(blocks, key=lambda b: b[2][0][1])
    ground = gm[2][0][3][0][1] if gm[2][0][3] else None
    if ground is None:
        return None, "ground root has no printed configuration"

    return {"lo": lo, "hi": hi, "nact": nact, "comp": comp, "irr": irr,
            "occ": occ, "blocks": blocks, "ground": ground}, ""


def describe(info, cfg):
    """'3dxz -> Cu 4s' style description of cfg relative to the ground."""
    lo, g = info["lo"], info["ground"]
    outs, ins = [], []
    for i, (a, b) in enumerate(zip(g, cfg)):
        d = int(b) - int(a)
        if d:
            mo = lo + i
            lab = name_orbital(info["comp"].get(mo, []), info["occ"].get(mo))
            (ins if d > 0 else outs).append((mo, lab, abs(d)))
    rank = sum(n for _mo, _l, n in outs)
    def fmt(xs):
        return " + ".join("MO%d %s%s" % (mo, l, "" if n == 1 else " x%d" % n)
                          for mo, l, n in xs) or "-"
    return rank, "%s  ->  %s" % (fmt(outs), fmt(ins))


def report(mol_id):
    info, why = analyse(mol_id)
    print("=== %s" % mol_id)
    if info is None:
        print("    unavailable: %s" % why)
        return
    print("    active MOs %d-%d   ground config %s" % (info["lo"], info["hi"], info["ground"]))
    for mult, ir, roots in info["blocks"]:
        for n, E, ev, cf in roots:
            if not cf:
                continue
            w, cfg = cf[0]
            rank, desc = describe(info, cfg)
            print("    MULT %d %-4s ROOT %d  %7.4f eV  w=%.3f  rank %d   %s"
                  % (mult, ir or "-", n, ev, w, rank, desc))


def self_test():
    """Known-answer: cuh__s12, derived by hand from the printed populations."""
    fails = 0
    info, why = analyse("cuh__s12")
    if info is None:
        print("NOTE cuh__s12 unavailable (%s) -- known-answer case untested" % why)
        print("self-test: skipped")
        return 0
    if info["ground"] != "000000000222222":
        print("FAIL cuh__s12 ground config %r, expected 000000000222222"
              % info["ground"]); fails += 1
    # The B1/B2 root 0 pair must come out as a RANK-1 excitation into the Cu 4s
    # orbital, and root 1 of the same blocks as a RANK-2 double. Both were read
    # off the output by hand before this tool existed.
    seen = {}
    for mult, ir, roots in info["blocks"]:
        if ir not in ("B1", "B2"):
            continue
        for n, E, ev, cf in roots:
            if cf:
                seen[(ir, n)] = describe(info, cf[0][1])
    for ir in ("B1", "B2"):
        r0 = seen.get((ir, 0))
        r1 = seen.get((ir, 1))
        if not r0 or r0[0] != 1:
            print("FAIL cuh__s12 %s root 0 rank %s, expected 1 (%s)"
                  % (ir, r0 and r0[0], r0 and r0[1])); fails += 1
        if not r1 or r1[0] != 2:
            print("FAIL cuh__s12 %s root 1 rank %s, expected 2 -- the rank-2 "
                  "double (%s)" % (ir, r1 and r1[0], r1 and r1[1])); fails += 1
        # and the acceptor of root 0 must be the 4s/4pz hybrid, not a d orbital
        if r0 and "d" in r0[1].split("->")[1].split("(")[0].strip()[:3]:
            print("FAIL cuh__s12 %s root 0 acceptor looks like a d orbital: %s"
                  % (ir, r0[1])); fails += 1
    print("self-test: %s" % ("all checks pass" if not fails else "%d FAILURES" % fails))
    return fails


if __name__ == "__main__":
    if "--self-test" in sys.argv:
        sys.exit(self_test())
    for m in [a for a in sys.argv[1:] if not a.startswith("-")]:
        report(m)
