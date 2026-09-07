#!/usr/bin/env python3
"""Do the banked computed_eV values in benchmark_results.csv appear in the runs?

The questdb counterpart of decision/tools/verify_banked.py, which found 5 real
errors in 969 rows there.  Every value in benchmark_results.csv was read off a
state table on screen and handed to qtools/score.py; score.py guards the KEY
(mol_id, state_label, method) but has no way to check the NUMBER.  Nothing else
in this arm compares the CSV against the output it claims to summarise.

It is a TRANSCRIPTION check, not a chemistry check: agreement means the number
in the CSV is a number some run of that spec actually produced.  It says
nothing about whether the right root was matched to the right reference state.

Deliberately NOT a fresh parser (CLAUDE.md: "Reuse and extend one scoring
module across checkpoints rather than rewriting it; the rewrite is where the
bug gets reintroduced").  It calls casscf_agent.parsing's own transition-block
code path -- the same one parse_orca_output uses to fill state_energies and
nevpt2_state_energies -- so a value that verifies here is a value the arm's
own parser reports.

Two failure modes it is built to separate, both observed in the blind arm:

  wrong_table   `SA-CASSCF TRANSITION ENERGIES` and `NEVPT2 TRANSITION
                ENERGIES` share the column layout STATE ROOT MULT [IRREP]
                DE/a.u. DE/eV, so a row read by shape rather than by the
                header above it is a CASSCF value wearing an NEVPT2 row's
                clothes.  Checking each banked value against BOTH tables and
                reporting which one holds it is the only way to see this; a
                single-table check reports it as a clean miss or, worse, as a
                pass.
  foreign       the value is in no output of this spec but IS in another
                spec's.  Cross-molecule copies are invisible to any
                column-level schema check -- the row stays well formed.

Under `! UseSym` several irrep blocks share a multiplicity, so (mult, root) is
not unique; this reads roots_by_block, keyed (mult, irrep, root), which is
collision-free either way.  A (mult, root) key silently drops most states of a
symmetry run -- measured on this same corpus in the blind arm.

THE CASSCF ENERGIES ARE IN TWO DIFFERENT PLACES and a checker reading only one
is blind to a whole class of runs.  ORCA prints `SA-CASSCF TRANSITION ENERGIES`
only when the run has more than one state-average block; a SINGLE-block run
(one mult, one irrep -- very common in this arm) prints its CASSCF excitation
energies only as `ROOT n: E= ... Eh ... eV` lines inside `CAS-SCF STATES FOR
BLOCK`.  Reading the transition table alone reported 104 sound SA-CASSCF rows
as unverifiable, all of one shape, which is the failure mode of a check that
prints nothing and looks like a quiet run.  Both sources are read here, and
excitation energies from the block listing are referenced to the GLOBAL minimum
over all blocks (CLAUDE.md: dE(m,k) = E(m,k) - E(ground_mult, 0)).

The block sections are sliced to the NEXT block header, or to end-of-text for
the last one -- never to a fixed character width.  qtools/rank_census.roots()
slices its final block at m.end()+20000, which truncates any final block longer
than that; the self-test below carries that as a known-fail case.

Usage:
    python qtools/verify_banked.py --self-test
    python qtools/verify_banked.py [--refresh] [--csv OUT.csv]
"""
from __future__ import annotations

import argparse
import collections
import csv
import json
import os
import pickle
import re
import sys
from pathlib import Path

QDBM = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(QDBM.parent / "code"))
from casscf_agent import parsing  # noqa: E402

RESULTS = QDBM / "logs" / "benchmark_results.csv"
RUNS = QDBM / "runs"
CACHE = QDBM / "logs" / ".verify_banked_cache.pkl"
# Bumped whenever the shape stored per output changes. Without it a cache
# written by an older version is loaded silently and the new fields read as
# empty -- a checker reporting nothing, which looks like a clean run.
CACHE_VERSION = 3

# Both sides are rounded independently -- the CSV to 3-4 decimals, the table to
# 3 -- so two roundings of one underlying value can differ by a full 0.001.
# A tolerance below that reports rounding as error; this was got wrong three
# times in the blind arm before it was right.  Widened by half a meV of slack.
TOL_EV = 0.0015

# A method may legitimately be sourced from more than one place in the output.
METHOD_SOURCES = {"SA-CASSCF": ("casscf", "casscf_blocks"), "SC-NEVPT2": ("nevpt2",)}
OTHER_SOURCES = {"SA-CASSCF": ("nevpt2",), "SC-NEVPT2": ("casscf", "casscf_blocks")}

BLOCK_HDR = "CAS-SCF STATES FOR BLOCK"
# The block header names the multiplicity and, under `! UseSym`, the irrep --
# so a SINGLE-block run, which prints no transition table at all, still says
# which state block its roots belong to. Without this the 99 rows whose value
# came from a block listing carry no irrep and cannot be identity-checked.
# IRREP may be written with or without a space after "=" (`IRREP= A'`,
# `IRREP=B1u`), and is ABSENT entirely when symmetry is off.
BLOCK_HDR_RE = re.compile(
    r"CAS-SCF STATES FOR BLOCK\s+(\d+)\s+MULT=\s*(\d+)"
    r"(?:\s+IRREP=\s*(\S+))?\s+NROOTS=\s*(\d+)")
ROOT_RE = re.compile(r"^\s*ROOT\s+(\d+):\s+E=\s*(-?[\d.]+)", re.M)
HARTREE_TO_EV = 27.211386245988


# --------------------------------------------------------------- extraction
def tables(text: str) -> dict[str, list[float]]:
    """{'casscf': [DE/eV...], 'nevpt2': [...]} from one output's text.

    Mirrors parse_orca_output's own two calls to _parse_transition_block, with
    one deliberate widening: it takes EVERY occurrence of each header, not just
    the first.  parse_orca_output takes the first because the ladder wants one
    answer per run; a transcription check wants to be generous about WHERE a
    number may have been read from, since the risk here is a false miss.  The
    discrimination that matters -- which of the two tables holds the value --
    is unaffected, because the two headers are still matched separately.
    """
    out = {"casscf": [], "nevpt2": [], "casscf_blocks": [],
           "casscf_abs": [], "nevpt2_abs": []}
    for tag, header_re in (("casscf", parsing.SA_CASSCF_TRANSITION_HEADER_RE),
                           ("nevpt2", parsing.NEVPT2_TRANSITION_HEADER_RE)):
        for h in header_re.finditer(text):
            e0, des, _rbm, rbb = parsing._parse_transition_block(text, h.end())
            if e0 is None:
                continue
            out[tag].extend(rbb.values())
            out[tag + "_abs"].append(e0)
            out[tag + "_abs"].extend(e0 + de for de in des)
    out["casscf_blocks"] = block_excitations(text)
    out["casscf_abs"].extend(e for _b, _r, e in block_absolute_energies(text))
    # KEYED roots, for the pairing audit: (mult, irrep, root) -> DE/eV. The
    # key is what makes a state identifiable -- a bare list of energies says
    # a number was produced, never by WHICH root, and the root is what
    # carries the multiplicity and irrep a reference state names.
    out["keyed"] = {"casscf": {}, "nevpt2": {}}
    for tag, header_re in (("casscf", parsing.SA_CASSCF_TRANSITION_HEADER_RE),
                           ("nevpt2", parsing.NEVPT2_TRANSITION_HEADER_RE)):
        for h in header_re.finditer(text):
            e0, des, _rbm, rbb = parsing._parse_transition_block(text, h.end())
            if e0 is not None:
                out["keyed"][tag].update(rbb)
    # Block listings LAST, so a transition-table entry for the same key wins:
    # the table is ORCA's own summary of the converged result, the listing is
    # where it also appears.
    for k, v in block_roots_keyed(text).items():
        out["keyed"]["casscf"].setdefault(k, v)
    return out


def block_roots_keyed(text):
    """{(mult, irrep, root): DE/eV} from the block listings.

    Same delimiter slicing and same global-minimum reference as
    block_excitations, but carrying the block header's MULT and IRREP so the
    root can be IDENTIFIED and not merely counted. irrep is None with
    symmetry off, which is a real gap and is reported as one.
    """
    heads = list(BLOCK_HDR_RE.finditer(text))
    if not heads:
        return {}
    rows = []
    for i, h in enumerate(heads):
        end = heads[i + 1].start() if i + 1 < len(heads) else len(text)
        mult, irrep = int(h.group(2)), h.group(3)
        for m in ROOT_RE.finditer(text, h.end(), end):
            rows.append((mult, irrep, int(m.group(1)), float(m.group(2))))
    if not rows:
        return {}
    e0 = min(r[3] for r in rows)
    return {(mult, irrep, root): (e - e0) * HARTREE_TO_EV
            for mult, irrep, root, e in rows}


def block_absolute_energies(text):
    """[(block_index, root, E/Eh)] over every `CAS-SCF STATES FOR BLOCK` section.

    Same restriction as rank_census.roots(): `ROOT n: E=` lines also appear in
    the orbital-optimisation log, and pooling those puts unconverged iterates
    into the spectrum (CLAUDE.md).  Only lines inside a block section count.

    Sliced to the next block header, or to end-of-text for the last block.
    """
    out = []
    starts = [m.end() for m in re.finditer(BLOCK_HDR, text)]
    for i, s in enumerate(starts):
        end = starts[i + 1] - len(BLOCK_HDR) if i + 1 < len(starts) else len(text)
        for m in ROOT_RE.finditer(text, s, end):
            out.append((i, int(m.group(1)), float(m.group(2))))
    return out


def block_excitations(text):
    """CASSCF excitation energies in eV from the block listings.

    Referenced to the GLOBAL minimum over all blocks, which is CLAUDE.md's
    dE(m,k) = E(m,k) - E(ground_mult, 0): a single block's own root 0 is not
    the ground state when another block holds something lower.
    """
    rows = block_absolute_energies(text)
    if not rows:
        return []
    e0 = min(e for _b, _r, e in rows)
    return [(e - e0) * HARTREE_TO_EV for _b, _r, e in rows]


def scan(paths, verbose=True):
    """path -> tables, reading each output once."""
    got = {}
    for i, p in enumerate(paths):
        if verbose and i % 200 == 0:
            print("  ...%d/%d %s" % (i, len(paths), p.parent.name), file=sys.stderr)
        try:
            got[str(p)] = tables(p.read_text(errors="replace"))
        except OSError as exc:
            got[str(p)] = {"casscf": [], "nevpt2": [], "error": str(exc)}
    return got


def load_scan(refresh=False):
    paths = sorted(RUNS.glob("*/*/*.out"))
    if not refresh and CACHE.exists():
        with open(CACHE, "rb") as fh:
            blob = pickle.load(fh)
        if (isinstance(blob, dict) and blob.get("version") == CACHE_VERSION
                and set(blob.get("data", {})) == {str(p) for p in paths}):
            return blob["data"]
    got = scan(paths)
    with open(CACHE, "wb") as fh:
        pickle.dump({"version": CACHE_VERSION, "data": got}, fh)
    return got


# ------------------------------------------------------------------ matching
def _hit(values, target, tol=TOL_EV):
    return any(abs(v - target) <= tol for v in values)


def classify(mol_id, label, method, value, by_spec, by_molecule):
    """Where does `value` appear?  Tiers, strongest first.

    Returns (verdict, evidence).  The tiers exist because "found" is not one
    thing: found in this spec's attempt is what a clean row looks like; found
    only in a probe directory, only in the other method's table, or only in a
    different spec's output are three distinct defects with different repairs.
    """
    want = METHOD_SOURCES[method]
    other = OTHER_SOURCES[method]
    spec_files = by_spec.get(mol_id, {})

    attempts = {p: t for p, t in spec_files.items() if "/attempt_" in p}
    probes = {p: t for p, t in spec_files.items() if "/attempt_" not in p}

    for tier, pool in (("own_attempt", attempts), ("own_probe", probes)):
        for p, t in sorted(pool.items()):
            for src in want:
                if _hit(t.get(src, ()), value):
                    return tier, "%s [%s]" % (p, src)
    # the blind arm's "right shape, wrong table"
    for p, t in sorted(spec_files.items()):
        for src in other:
            if _hit(t.get(src, ()), value):
                return "wrong_table", "%s [%s]" % (p, src)
    # a sibling spec of the same molecule -- legitimate for shared stage-1
    # identification runs, but it has to be visible, not assumed
    mol = mol_id.split("__")[0]
    for sib, files in sorted(by_molecule.get(mol, {}).items()):
        if sib == mol_id:
            continue
        for p, t in sorted(files.items()):
            for src in want:
                if _hit(t.get(src, ()), value):
                    return "sibling_spec", "%s [%s]" % (p, src)
    # A CROSS-JOB difference, which is a documented construction rather than a
    # defect: a block that does not contain the molecule's ground state reports
    # transitions from its own lowest root, so CLAUDE.md prescribes combining
    # blocks through ABSOLUTE energies, dE(m,k) = E(m,k) - E(ground_mult, 0),
    # taking the ground from another run of the same molecule. con__s03 is
    # exactly this: a quartet-only run scored against con__s00's doublet
    # ground, reproducing 3.9648 / 2.7712 eV to four decimals. Such a value is
    # in no single output by construction, so a checker without this tier
    # reports a sound, documented row as a miss.
    #
    # Weaker evidence than the tiers above, and scoped accordingly: the ground
    # must come from the SAME MOLECULE, and this is reached only after every
    # direct route has failed.
    abskey = {"SA-CASSCF": "casscf_abs", "SC-NEVPT2": "nevpt2_abs"}[method]
    mine = [e for t in spec_files.values() for e in t.get(abskey, ())]
    if mine:
        for sib, files in sorted(by_molecule.get(mol, {}).items()):
            for p, t in sorted(files.items()):
                for g in t.get(abskey, ()):
                    if any(abs((e - g) * HARTREE_TO_EV - value) <= TOL_EV
                           for e in mine):
                        return "cross_job_dE", "%s [ground from %s]" % (abskey, sib)

    # Anywhere at all. NOT evidence of a cross-molecule copy on its own: at a
    # 1.5 meV tolerance over ~2500 outputs, a coincidental match somewhere in
    # the corpus is likely for any plausible excitation energy. It is reported
    # only to say the search was exhaustive -- "not in its own spec" is the
    # finding, and this tier does not strengthen it.
    for other_mol, specs in sorted(by_molecule.items()):
        if other_mol == mol:
            continue
        for sib, files in sorted(specs.items()):
            for p, t in sorted(files.items()):
                for src in want:
                    if _hit(t.get(src, ()), value):
                        return "elsewhere_in_corpus", "%s [%s]" % (p, src)
    return "not_found", ""


def _num(s):
    s = (s or "").strip()
    try:
        return float(s)
    except ValueError:
        return None


def run(refresh=False, out_csv=None):
    scanned = load_scan(refresh=refresh)
    by_spec = collections.defaultdict(dict)
    by_molecule = collections.defaultdict(lambda: collections.defaultdict(dict))
    for p, t in scanned.items():
        mol_id = Path(p).parent.parent.name
        by_spec[mol_id][p] = t
        by_molecule[mol_id.split("__")[0]][mol_id][p] = t

    with open(RESULTS) as fh:
        rows = list(csv.DictReader(fh))

    tally = collections.Counter()
    detail = []
    for r in rows:
        v = _num(r["computed_eV"])
        if v is None:
            tally["no_value"] += 1
            continue
        verdict, ev = classify(r["mol_id"], r["state_label"], r["method"], v,
                               by_spec, by_molecule)
        tally[verdict] += 1
        if verdict != "own_attempt":
            detail.append((r["mol_id"], r["state_label"], r["method"], v, verdict, ev))

    print("=" * 70)
    print("TRANSCRIPTION CHECK -- banked value vs the runs that produced it")
    print("=" * 70)
    print("  outputs scanned          %5d" % len(scanned))
    print("  rows with a value        %5d" % sum(v for k, v in tally.items()
                                                 if k != "no_value"))
    print("  rows with no value       %5d" % tally["no_value"])
    print()
    for k in ("own_attempt", "own_probe", "sibling_spec", "cross_job_dE",
              "wrong_table", "elsewhere_in_corpus", "not_found"):
        if tally[k]:
            print("  %-18s %5d" % (k, tally[k]))
    print()
    if detail:
        print("NON-ROUTINE ROWS")
        for d in sorted(detail, key=lambda x: (x[4], x[0])):
            print("  %-14s %-28s %-10s %9.4f  %-16s %s"
                  % (d[0], d[1][:28], d[2], d[3], d[4],
                     Path(d[5]).parent.name if d[5] else ""))
    if out_csv:
        with open(out_csv, "w", newline="") as fh:
            w = csv.writer(fh, lineterminator="\n")
            w.writerow(["mol_id", "state_label", "method", "computed_eV",
                        "verdict", "evidence"])
            w.writerows(detail)
        print("\nwrote %s" % out_csv)
    return tally, detail


# ----------------------------------------------------------------- self-test
CASSCF_BLOCK = """
------------------------------
SA-CASSCF TRANSITION ENERGIES
------------------------------

LOWEST ROOT (ROOT 0, MULT 1, IRREP  A') =  -153.024072984 Eh
   STATE   ROOT MULT IRREP DE/a.u.    DE/eV
      1:    0    1   A"   0.166580     4.533
      2:    1    1   A'   0.250000     6.803
"""
NEVPT2_BLOCK = """
------------------------------
NEVPT2 TRANSITION ENERGIES
------------------------------

LOWEST ROOT (ROOT 0, MULT 1, IRREP  A') =  -153.524072984 Eh
   STATE   ROOT MULT IRREP DE/a.u.    DE/eV
      1:    0    1   A"   0.162382     4.419
"""


def self_test():
    """One known-correct and one known-wrong case per behaviour."""
    t = tables(CASSCF_BLOCK + NEVPT2_BLOCK)
    # KNOWN-CORRECT: both tables parse, and are kept APART.
    cas = sorted(round(x, 3) for x in t["casscf"])
    pt2 = sorted(round(x, 3) for x in t["nevpt2"])
    assert cas == [0.0, 4.533, 6.803], cas
    assert pt2 == [0.0, 4.419], pt2

    by_spec = {"x__s00": {"/runs/x__s00/attempt_01/x.out":
                          tables(CASSCF_BLOCK + NEVPT2_BLOCK)}}
    by_mol = {"x": by_spec}

    # KNOWN-CORRECT: a value in the right table of the spec's own attempt.
    assert classify("x__s00", "A", "SA-CASSCF", 4.533, by_spec, by_mol)[0] == "own_attempt"
    assert classify("x__s00", "A", "SC-NEVPT2", 4.419, by_spec, by_mol)[0] == "own_attempt"

    # KNOWN-WRONG 1: the blind arm's "right shape, wrong table" -- a CASSCF
    # number banked under SC-NEVPT2 must NOT read as a pass.
    assert classify("x__s00", "A", "SC-NEVPT2", 4.533, by_spec, by_mol)[0] == "wrong_table"
    assert classify("x__s00", "A", "SA-CASSCF", 4.419, by_spec, by_mol)[0] == "wrong_table"

    # KNOWN-WRONG 2: a number in no table at all.
    assert classify("x__s00", "A", "SA-CASSCF", 5.111, by_spec, by_mol)[0] == "not_found"

    # KNOWN-WRONG 3: a value absent from its own spec but present elsewhere in
    # the corpus. The tier is reported, but see its comment: at this tolerance
    # a coincidental match is likely, so it is NOT read as a copy.
    by_mol2 = {"x": {"x__s00": {}}, "y": by_spec}
    assert classify("x__s00", "A", "SA-CASSCF", 4.533, {"x__s00": {}}, by_mol2)[0] \
        == "elsewhere_in_corpus"

    # KNOWN-CORRECT: tolerance admits a legitimate double rounding (0.001)...
    assert classify("x__s00", "A", "SA-CASSCF", 4.534, by_spec, by_mol)[0] == "own_attempt"
    # ...and KNOWN-WRONG 4: refuses a genuine disagreement just past it.
    assert classify("x__s00", "A", "SA-CASSCF", 4.540, by_spec, by_mol)[0] == "not_found"

    # --- the block-listing source (single-block runs print no transition table)
    # Real text from runs/acrolein__s01/attempt_02 -- a spec whose banked
    # SA-CASSCF 8.8492 lives ONLY here, the run printing no transition table.
    # Deliberately not invented: a self-made fixture agrees with whatever the
    # parser does and hides exactly the false positives this exists to catch.
    blocks = """
CAS-SCF STATES FOR BLOCK  0 MULT= 1 IRREP= A' NROOTS= 4
ROOT   0:  E=    -190.8829724254 Eh
      0.90000 [    50]: 222000
ROOT   3:  E=    -190.5577699595 Eh  8.849 eV  71373.7 cm**-1
      0.74206 [    75]: 001122
"""
    # KNOWN-CORRECT: the excitation energy is recovered from the Eh column at
    # full precision, not from the 3-decimal eV column.
    ex = sorted(block_excitations(blocks))
    assert len(ex) == 2 and abs(ex[0]) < 1e-12, ex
    assert abs(ex[1] - 8.8492) < 5e-4, ex[1]     # the banked value, to 4 dp

    # KNOWN-CORRECT: a real single-block run verifies as own_attempt.
    by_spec_b = {"z__s00": {"/runs/z__s00/attempt_01/z.out": tables(blocks)}}
    assert classify("z__s00", "A", "SA-CASSCF", 8.8492, by_spec_b,
                    {"z": by_spec_b})[0] == "own_attempt"
    # KNOWN-WRONG 6: a CASSCF block value must NOT verify an SC-NEVPT2 row --
    # the wrong-table discrimination has to survive the new source.
    assert classify("z__s00", "A", "SC-NEVPT2", 8.8492, by_spec_b,
                    {"z": by_spec_b})[0] == "wrong_table"

    # KNOWN-CORRECT: the block header identifies the roots of a single-block
    # run, which prints no transition table -- so its rows can still be
    # identity-checked. Real header text from acrolein__s01/attempt_02.
    kb = block_roots_keyed(blocks)
    assert set(kb) == {(1, "A'", 0), (1, "A'", 3)}, kb
    assert abs(kb[(1, "A'", 3)] - 8.8492) < 5e-4, kb
    # KNOWN-CORRECT: symmetry OFF prints no IRREP field, and the key must then
    # carry None rather than silently borrowing a neighbouring block's irrep.
    nosym = blocks.replace(" IRREP= A'", "")
    kn = block_roots_keyed(nosym)
    assert set(kn) == {(1, None, 0), (1, None, 3)}, kn
    # KNOWN-CORRECT: IRREP written without a space after "=" is the same field.
    tight = blocks.replace("IRREP= A'", "IRREP=B1u")
    assert set(block_roots_keyed(tight)) == {(1, "B1u", 0), (1, "B1u", 3)}, \
        block_roots_keyed(tight)

    # KNOWN-WRONG 7: `ROOT n: E=` lines outside a block section are optimiser
    # iterates. Pooling them puts unconverged energies into the spectrum.
    iterates = "ROOT   0:  E=    -100.0 Eh\nROOT   1:  E=    -99.0 Eh\n"
    assert block_excitations(iterates) == [], block_excitations(iterates)

    # KNOWN-WRONG 8: the final block must be sliced to END-OF-TEXT, not to a
    # fixed width. rank_census.roots() uses m.end()+20000 and truncates here.
    padded = blocks + ("\n# filler" * 4000) + \
        "\nROOT   2:  E=    -190.0000000000 Eh\n      0.5 [ 1]: 111\n"
    assert len(block_absolute_energies(padded)) == 3, \
        "final block truncated by a width instead of a delimiter"

    # --- cross-job dE, with the real con__s03 / con__s00 absolute energies.
    # A quartet-only run scored against the doublet ground of a sibling spec.
    quartet = {"casscf_abs": [-167.010401863], "nevpt2_abs": [-167.405821610],
               "casscf": [], "nevpt2": [], "casscf_blocks": []}
    doublet = {"casscf_abs": [-167.156105897], "nevpt2_abs": [-167.507662237],
               "casscf": [], "nevpt2": [], "casscf_blocks": []}
    by_spec_c = {"con__s03": {"/runs/con__s03/attempt_05/con__s03.out": quartet}}
    by_mol_c = {"con": {"con__s03": by_spec_c["con__s03"],
                        "con__s00": {"/runs/con__s00/attempt_01/con__s00.out": doublet}}}
    # KNOWN-CORRECT: both banked values are recovered as cross-job differences.
    for meth, val in (("SA-CASSCF", 3.9648), ("SC-NEVPT2", 2.7712)):
        v, _e = classify("con__s03", "4Pi", meth, val, by_spec_c, by_mol_c)
        assert v == "cross_job_dE", (meth, v)
    # KNOWN-WRONG 9: the tier must not manufacture a match for a value that is
    # no difference of the pair -- otherwise it launders every miss into a pass.
    assert classify("con__s03", "4Pi", "SA-CASSCF", 5.5000,
                    by_spec_c, by_mol_c)[0] == "not_found"
    # KNOWN-WRONG 10: the ground must come from the SAME molecule. With the
    # doublet filed under a different molecule the difference is unavailable.
    by_mol_far = {"con": {"con__s03": by_spec_c["con__s03"]},
                  "other": {"other__s00": {"/x.out": doublet}}}
    assert classify("con__s03", "4Pi", "SA-CASSCF", 3.9648,
                    by_spec_c, by_mol_far)[0] != "cross_job_dE"

    # KNOWN-WRONG 5: a (mult, root) key would collide two irrep blocks sharing
    # a multiplicity and lose one; roots_by_block must keep both.
    two_irreps = """
SA-CASSCF TRANSITION ENERGIES
LOWEST ROOT (ROOT 0, MULT 1, IRREP  A1) =  -100.0 Eh
   STATE   ROOT MULT IRREP DE/a.u.    DE/eV
      1:    0    1   B1   0.100000     2.721
      2:    0    1   B2   0.200000     5.442
"""
    vals = sorted(round(x, 3) for x in tables(two_irreps)["casscf"])
    assert vals == [0.0, 2.721, 5.442], vals

    print("self-test: all checks pass")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--self-test", action="store_true")
    ap.add_argument("--refresh", action="store_true",
                    help="re-read every .out instead of using the cache")
    ap.add_argument("--csv", default=None)
    a = ap.parse_args()
    if a.self_test:
        self_test()
        return 0
    self_test()          # never report a verdict from an untested checker
    run(refresh=a.refresh, out_csv=a.csv)
    return 0


if __name__ == "__main__":
    sys.exit(main())
