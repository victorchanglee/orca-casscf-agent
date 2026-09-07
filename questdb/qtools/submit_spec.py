#!/usr/bin/env python3
"""Render one QUESTDB spec into a sidecar + state.json and submit it.

MECHANICS ONLY. Everything this writes is copied from logs/spec_index.csv --
the active space, the state-average, the multiplicity and the geometry are
GIVEN CONTROLS under questdb/TASK.md, not decisions. The two things that are
not simply copied are both derived by an audited route and recorded as such:

  nel     qtools/derive_nel.py, valence route where the published norb equals
          the molecule's valence orbital count (self-tested against three
          cases confirmed by exact reproduction), frontier interleave
          otherwise.
  guess   whichever of the prepped orderings qtools/window_pattern.py predicts
          will realise the published per-irrep counts. A MATCH is a hypothesis,
          so the realised space is still read back from the submitted run's own
          output before any energy is believed (CLAUDE.md readback 3).

The irrep INDEX for each label is not assumed from a remembered convention --
it is read from `irrep_map` supplied by the caller, which must itself have been
measured from an ORCA output of this point group (CLAUDE.md: "an `irrep` index
is a per-point-group convention, not portable ... a wrong index computes a
real, cleanly converged state at a plausible energy -- just not the intended
one").

Usage:
    python qtools/submit_spec.py <mol_id> --guess sym --nel 11 [--no-submit]
"""
from __future__ import annotations

import argparse
import csv
import io
import json
import math
import re
import os
import glob
import subprocess
import sys

QDBM = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(QDBM, "code"))
sys.path.insert(0, os.path.join(QDBM, "qtools"))

# MEASURED, not remembered. Two independent sources agree:
#
#   1. ORCA's own run output. ch2o+ returned "A1 root 0" for index 0 and B1/B2
#      for 2/3; bo2 requested irreps 2,3,6,7 and returned B2g,B3g,B2u,B3u.
#   2. The `Irrep X has N symmetry adapted basis functions (ofs=...)` listing
#      in the symmetry setup block, which enumerates irreps in ORCA's internal
#      index order. Read off glyoxal (C2h), criegee (Cs) and ethylene (D2h).
#
# Source 2 is what supplies C2h and Cs, where nothing had been measured before;
# it is trustworthy here precisely because on D2h it reproduces source 1's
# independently measured mapping exactly. A wrong index does not error -- it
# computes a real, cleanly converged state at a plausible energy that is simply
# not the intended one -- so the acceptance condition stays the reported IRREP=
# label in the run's own output, never the index that was requested.
IRREP_INDEX = {
    "c2v": {"a1": 0, "a2": 1, "b1": 2, "b2": 3},
    "d2h": {"ag": 0, "b1g": 1, "b2g": 2, "b3g": 3,
            "au": 4, "b1u": 5, "b2u": 6, "b3u": 7},
    "cs": {"a'": 0, 'a"': 1},
    "c2h": {"ag": 0, "bg": 1, "au": 2, "bu": 3},
}


def norm(s):
    t = s.strip().lower()
    for a, b in ((u"’", "'"), (u"‘", "'"),
                 (u"”", '"'), (u"“", '"')):
        t = t.replace(a, b)
    return t.replace("''", '"')


def spec(mol_id):
    for r in csv.DictReader(open(os.path.join(QDBM, "logs", "spec_index.csv"))):
        if r["mol_id"] == mol_id:
            return r
    raise SystemExit("%s not in spec_index" % mol_id)


def blocks(r, group, add_ground=True, block_labels=None):
    """(mults, nroots, irreps, note) strings for the %casscf block.

    When the spec's multiplicity is ABOVE the molecule's ground multiplicity, a
    ground block is prepended (see ground_block). Without it the run reports dE
    from its own lowest root of that multiplicity rather than from the ground,
    which is not the published quantity.

    `block_labels` (S144) overrides the irrep labels used for the STATE BLOCKS
    only, for specs whose published labels name a different point group than the
    one ORCA works in -- QUESTDB labels ketene, diazomethane and cyanoacetylene
    in Cs while ORCA reduces them to C2v. It deliberately does NOT touch
    `point_group_labels`, because that same field carries the published
    per-irrep ACTIVE SPACE breakdown ("6,3" over a'/a"), which must stay in the
    published group so the space readback still compares like with like via
    group_correlation. Overriding both from one flag would silently reinterpret
    a Cs space as a C2v one.
    """
    labels = [norm(x) for x in (block_labels or r["point_group_labels"]).split(",")]
    sa = [int(x) for x in r["state_average"].split(",")]
    idx = IRREP_INDEX[group]
    unknown = [l for l in labels if l not in idx]
    if unknown:
        raise SystemExit("no measured irrep index for %s in %s -- measure it "
                         "from an ORCA output of this group first" % (unknown, group))
    m, n, i = [], [], []
    note = ""
    # S200: roots the prepended ground block already accounts for, per irrep.
    # The published tuple counts roots for the WHOLE calculation INCLUDING the
    # ground -- so a ground block must be paid for out of that tuple, not added
    # on top of it. Derived from the source tables, not from which reading
    # scores well: in clo2_mrpt.json every one of nine rows carries exactly one
    # root in B1 and ClO2's ground term is 2B1, quartet rows included
    # (14B2 = (0,1,1,0) = 1 doublet B1 ground + 1 quartet B2 target); cn_mrpt.json
    # agrees over its nine. The `mult` column names the TARGET state's
    # multiplicity, not the calculation's. Before this fix every spec above its
    # ground multiplicity ran with ONE ROOT TOO MANY.
    ground_credit = {}
    if add_ground:
        gm, girr = ground_block(r["canonical_name"])
        # REFUSE rather than silently omit. ground_block reads the ground irrep
        # from this molecule's own converged outputs, so it returns None when the
        # molecule has no converged run yet -- which is exactly the situation for
        # a freshly prepped molecule. Without this guard a spec above the ground
        # multiplicity renders as a single-multiplicity job and reports dE from
        # its own lowest root of that multiplicity: a plausible number for the
        # wrong quantity, with the HF gate and CI-weight readback inapplicable
        # rather than passed. Caught on zns__s04/s05, which went out as
        # "mults=3,3,3" with no ground block at all.
        spec_mult = int(r["mult"])
        if gm is None and spec_mult != int(min_mult(r["canonical_name"])):
            raise SystemExit(
                "%s: multiplicity %d is above this molecule's ground (%s) but no "
                "ground block can be determined -- no converged run of %s exists "
                "yet to read the ground irrep from. Run a ground-multiplicity "
                "spec first, then resubmit this one."
                % (r["mol_id"], spec_mult, min_mult(r["canonical_name"]),
                   r["canonical_name"]))
        if gm is not None and int(r["mult"]) != gm:
            miss = [g for g in girr if norm(g) not in idx]
            if miss:
                raise SystemExit("%s: ground irrep %s not in the %s index map"
                                 % (r["mol_id"], miss, group))
            for g in girr:
                m.append(str(gm)); n.append("1"); i.append(str(idx[norm(g)]))
                ground_credit[norm(g)] = ground_credit.get(norm(g), 0) + 1
            # Refuse rather than guess if the published tuple has no root in the
            # ground irrep to pay for the block. Under the convention above that
            # cannot happen, so its occurrence means the convention does not hold
            # for this spec and it needs looking at, not a silent fallback.
            pub = {l: c for l, c in zip(labels, sa)}
            short = [g for g in ground_credit if pub.get(g, 0) < ground_credit[g]]
            if short:
                raise SystemExit(
                    "%s: published state-average %s has no root in the ground "
                    "irrep %s to account for the prepended ground block. The "
                    "published tuple is expected to INCLUDE the ground root; "
                    "this spec contradicts that, so it needs inspecting rather "
                    "than a guessed construction."
                    % (r["mol_id"], r["state_average"], short))
            note = ("Ground block prepended: mult %d, one root in %s, read from "
                    "this molecule's own converged output. The spec's own "
                    "multiplicity (%s) is above the ground one, so a "
                    "single-multiplicity block would report dE from its own "
                    "lowest root instead of from the ground - and would leave "
                    "the HF gate and the ground-CI-weight readback inapplicable "
                    "rather than passed. Convention measured on ch2o+__s03, "
                    "which reproduced its published SC-NEVPT2 to 1 meV this way. "
                    % (gm, "+".join(girr), r["mult"])
                    + ("Both components of the DEGENERATE ground pair are "
                       "included; averaging over one alone unbalances the "
                       "density. " if len(girr) > 1 else ""))
    for lab, cnt in zip(labels, sa):
        cnt -= ground_credit.get(lab, 0)     # the ground block already took these
        if cnt:
            m.append(r["mult"]); n.append(str(cnt)); i.append(str(idx[lab]))
    if not m:
        raise SystemExit("%s: empty state-average" % r["mol_id"])
    return ",".join(m), ",".join(n), ",".join(i), note


def published_nel(r):
    """`nel` from the docx FOOTNOTE, or None.

    Preferred over any derivation (sweep_notes S30): the footnotes state the
    reference space outright for 391 of 571 table rows. Matching is on
    (molecule, per-irrep space, state-average) -- the same three fields the
    spec row was built from -- and a candidate set that does not agree
    unanimously returns None rather than picking one, since two rows of a
    molecule can legitimately cite different reference spaces (beh cites
    seven).
    """
    path = os.path.join(QDBM, "logs", "spec_refspace.csv")
    if not os.path.exists(path):
        return None, ""
    # Normalise to DIGITS AND COMMAS ONLY. The refspace cell can carry a
    # trailing footnote marker -- zns prints "(5,3,3,0)a" -- so stripping just
    # whitespace and parentheses leaves "5,3,3,0a", which never matches the
    # spec's "5,3,3,0". That silently returned "no published nel" for every
    # molecule whose space cell is marked, which is indistinguishable from a
    # molecule that publishes nothing.
    def _sp(x):
        return re.sub(r"[^0-9,]", "", str(x))
    want_space = _sp(r["active_space"])
    want_sa = _sp(r["state_average"])
    cands = []
    for x in csv.DictReader(open(path)):
        if x["canonical_name"] != r["canonical_name"] or not x["ref_nel"]:
            continue
        if _sp(x["active_space"]) != want_space:
            continue
        if _sp(x["state_average"]) != want_sa:
            continue
        cands.append(x)
    if not cands:
        # FALLBACK for multi-alternative rows. A docx cell can offer several
        # active spaces at once -- scs prints "(5,2,2,1)a (6,3,3,2)b" -- so the
        # (space, state-average) key cannot match, even though build_spec_index
        # has already split the row into separate specs with distinct norb.
        # Resolve by the spec's own norb against the molecule's footnotes: if
        # exactly ONE footnote cites that orbital count, it is this spec's
        # footnote. Ambiguity returns None rather than a guess, and the norb
        # equality is the same structural constraint used to attach footnotes
        # in the first place.
        fp = os.path.join(QDBM, "logs", "spec_footnotes.csv")
        if os.path.exists(fp):
            byorb = [x for x in csv.DictReader(open(fp))
                     if x["canonical_name"] == r["canonical_name"]
                     and x["ref_norb"] and int(x["ref_norb"]) == int(r["norb"])]
            nels2 = {x["ref_nel"] for x in byorb}
            if len(nels2) == 1:
                return int(nels2.pop()), ("matched on norb=%s among this "
                                          "molecule's alternative spaces: %s"
                                          % (r["norb"], byorb[0]["text"][:70]))
        return None, ""
    nels = {c["ref_nel"] for c in cands}
    if len(nels) != 1:
        return None, "ambiguous: rows cite %s" % sorted(nels)
    c = cands[0]
    # the cited norb must equal the row's own per-irrep sum, or the footnote
    # attached to this row is not the one describing this space
    if int(c["ref_norb"]) != int(r["norb"]):
        return None, ("cited norb %s != spec norb %s" % (c["ref_norb"], r["norb"]))
    return int(c["ref_nel"]), c["footnote"]


def min_mult(base):
    """Lowest multiplicity among a molecule's own specs = its ground multiplicity.

    QUESTDB includes the ground state in every state-average, so the ground
    multiplicity necessarily appears in the table. Used only to decide whether a
    ground block is REQUIRED; the ground irrep itself is still read from a
    converged output, never inferred.
    """
    ms = [int(x["mult"]) for x in csv.DictReader(
              open(os.path.join(QDBM, "logs", "spec_index.csv")))
          if x["canonical_name"] == base and x["table_basis"] == "aug-cc-pVTZ"]
    return min(ms) if ms else None


def ground_block(base):
    """(mult, [irreps]) for this molecule's ground state, from its OWN outputs.

    A spec whose multiplicity is above the ground one cannot be run as a single
    block: the published dE is referenced to the GROUND state, but a
    single-multiplicity block reports gaps from its own lowest root, and both
    the HF gate and the ground-CI-weight readback become inapplicable rather
    than passed. The convention was settled by measurement on ch2o+__s03 --
    ground and target multiplicity in ONE job, one orbital set, reproduced the
    published SC-NEVPT2 to 1 meV.

    The ground irrep is READ from a converged run of this molecule, never
    assumed: ORCA prints "LOWEST ROOT (ROOT n, MULT m, IRREP x)". Where the
    ground is DEGENERATE -- a Pi term in a linear molecule, which arrives as
    two one-dimensional blocks -- both components are returned and both must be
    included, since averaging over one component of a degenerate pair
    structurally unbalances the density.
    """
    # S194: a run whose ground sits ABOVE HF is corrupt and must not be allowed to
    # define the molecule's ground state. cucl's runs split 15 reporting MULT=1
    # against 3 reporting MULT=3, and all three of the dissenters are the TRAH
    # attempts already identified as regressions (converged, right space, healthy
    # CI weight -- and hartrees above HF with the state ordering inverted). Taking
    # them at face value made `len(mults) != 1` and blocked six triplet specs with
    # "no converged run of cucl exists yet", which was both wrong and misleading:
    # converged runs existed in quantity, they simply disagreed because some were
    # corrupt.
    hf = {}
    try:
        import csv as _csv
        for _r in _csv.DictReader(open(os.path.join(QDBM, "logs", "hf_reference.csv"))):
            hf[(_r["molecule"], _r.get("charge", "0"), _r.get("mult", ""))] = float(_r["hf_energy_eh"])
    except Exception:                                      # noqa: BLE001
        hf = {}
    ref = next((v for (mol, _c, _m), v in hf.items() if mol == base), None)

    mults, irreps = set(), []
    for out in sorted(glob.glob(os.path.join(QDBM, "runs", base + "__*",
                                             "attempt_*", "*.out"))):
        try:
            t = open(out, errors="replace").read()
        except IOError:
            continue
        m = re.search(r"LOWEST ROOT \(ROOT \d+, MULT (\d+), IRREP\s+(\S+)\)", t)
        if not m:
            continue
        # S262: a SINGLE-MULTIPLICITY run above the ground multiplicity cannot
        # testify about the ground state. Its "LOWEST ROOT" is the lowest root of
        # ITS OWN multiplicity -- which is exactly the failure this whole function
        # exists to prevent (see the docstring), so counting such a run as
        # evidence lets the disease diagnose itself. Measured on cucl: 46 outputs
        # report MULT=1 and 3 report MULT=3, and all three dissenters are
        # cucl__s05 -- a mult-3 spec run as one triplet-only block. Two of them
        # sit BELOW the HF gate, so the S194 corruption filter does not catch
        # them, and `len(mults) != 1` then blocked cucl__s14/s16 with "no
        # converged run of cucl exists yet" while 46 sound ones did.
        _blocks = set(int(x) for x in re.findall(
            r"CAS-SCF STATES FOR BLOCK\s+\d+\s+MULT=\s*(\d+)", t))
        _mm = min_mult(base)
        if len(_blocks) == 1 and _mm is not None and _blocks != {_mm}:
            continue
        if ref is not None:
            _es = [float(x) for x in re.findall(
                r"^\s*ROOT\s+\d+:\s+E=\s*(-?[\d.]+)", t, re.M)]
            if _es and min(_es) > ref:      # ground above HF -> corrupt, ignore
                continue
        mults.add(int(m.group(1)))
        for lab in [m.group(2)] + [g.group(2) for g in re.finditer(
                r"^\s*\d+:\s+\d+\s+(\d+)\s+(\S+)\s+0\.000000\s+0\.000", t, re.M)]:
            if lab not in irreps:
                irreps.append(lab)
    if len(mults) != 1 or not irreps:
        return None, []
    return mults.pop(), irreps


def space_want(r):
    labels = [norm(x) for x in r["point_group_labels"].split(",")]
    cnts = [int(x) for x in r["active_space"].split(",")]
    return {l: c for l, c in zip(labels, cnts) if c}




def resources_for_dim(nel, norb):
    """(nprocs, maxcore_mb, mem) tiered on CI dimension. Returns the CHARGED size too.

    Anvil's `shared` partition "charges by cores requested or fractional memory,
    whichever is larger" (manual/anvil/job-submission.md). That makes MEMORY, not
    the core count, the thing that consumes the per-user CPU quota here: a job
    asking 16 cores and 64 GB is billed as NumCPUs=35, because 64 GB is roughly a
    quarter of a 256 GB / 128-core node. Measured directly with `scontrol show
    job` on this sweep's own queue, where 46 jobs sat on QOSMaxCpuPerUserLimit
    while requesting 64 GB apiece for CAS spaces of a few thousand determinants.

    So the memory request is sized to what ORCA is actually told to use
    (%maxcore x nprocs, with headroom) rather than left at a flat default, and
    both are tiered on the determinant count like the walltime. Keeping
    maxcore*nprocs strictly BELOW the requested memory matters: ORCA needs
    working space beyond %maxcore, and a job that exceeds its --mem is killed by
    the scheduler rather than slowed down.
    """
    from math import comb
    na = (nel + 1) // 2
    nb = nel - na
    if norb < na or norb < nb or nel < 0:
        return 16, 3000, "64G"
    dim = comb(norb, na) * comb(norb, nb)
    if dim < 1e5:
        return 8, 2500, "24G"      # 20 GB used of 24 GB asked; billed ~12 cores, not 35
    if dim < 1e7:
        return 16, 3000, "64G"     # the previous flat default, now only for mid-size
    if dim < 1e8:
        return 24, 4000, "128G"
    return 32, 5000, "200G"

def walltime_for_dim(nel, norb, do_nevpt2=True):
    """Tier the walltime on the determinant count, per CLAUDE.md's resource rule.

    dim = C(norb, n_alpha) * C(norb, n_beta) grows combinatorially in norb and is
    almost independent of how many roots are requested -- sizing on root count
    instead "has cost multiple job-cycles" (CLAUDE.md). The tiers below are set
    from this sweep's own measured distribution (median 108 s, p90 20 min, max
    5.4 h over 336 completed jobs), with generous headroom: a TIMEOUT on a short
    job is a cheap rule-A retry, while a 6 h request on a 2-minute job blocks
    backfill for everything behind it.

    The SCF and integral transformation scale with the whole molecule and basis,
    not with norb, so there is a floor: a trivial active space in an augmented,
    high-zeta basis can still spend a long time before CASSCF even starts.
    """
    from math import comb
    na = (nel + 1) // 2
    nb = nel - na
    if norb < na or norb < nb or nel < 0:
        return "06:00:00"
    dim = comb(norb, na) * comb(norb, nb)
    if dim < 1e5:
        return "02:00:00"      # covers 98% of this sweep's completed jobs
    if dim < 1e7:
        return "06:00:00"
    if dim < 1e8:
        return "24:00:00"
    return "48:00:00"          # still inside shared's 96 h cap, at 1x charge

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("mol_id")
    ap.add_argument("--guess", required=True, help="sym | nat | rlx, or a .gbw path")
    ap.add_argument("--nel", type=int, help="omit to take the PUBLISHED value from the footnote")
    ap.add_argument("--group", default="c2v")
    ap.add_argument("--block-labels", dest="block_labels",
                    help="S144: irrep labels for the STATE BLOCKS in ORCA's own "
                         "point group, when the published labels name a different "
                         "group (e.g. 'a1,a2' for a Cs a'/a\" spec ORCA reduces "
                         "to C2v). Does not affect the published active-space "
                         "breakdown, which stays in the published group.")
    ap.add_argument("--elements", required=True, help="comma-separated")
    # Walltime is DERIVED FROM CI DIMENSION, not a flat default. Measured on this
    # sweep: 336 completed jobs had a MEDIAN elapsed of 108 s and 234 of them
    # finished under 5 minutes, while the old flat default asked for 6 h -- about
    # 200x the median need. CLAUDE.md: "Request only what the job needs: accurate
    # wall time, cores and memory are what let Slurm backfill the job, and
    # over-requesting also costs Fairshare priority." It also says to size by CI
    # DIMENSION and never by root count, which is what walltime_for_dim does.
    # An explicit --walltime still wins, for the cases sizing cannot see.
    ap.add_argument("--walltime", default=None,
                    help="override the CI-dimension-derived walltime")
    ap.add_argument("--notes", default="")
    ap.add_argument("--no-submit", action="store_true")
    ap.add_argument("--force", action="store_true",
                    help="resubmit a spec that is already scored (say why in --notes)")
    a = ap.parse_args()

    # Refuse to clobber a spec that has already been scored.
    #
    # This is not hypothetical bookkeeping. beh__s00/s01/s07 had been run,
    # readback-checked and scored; re-prepping the molecule and resubmitting
    # overwrote attempt_01 in place, and the replacement run for beh__s07
    # converged to a WORSE minimum -- 0.0246 Eh above the original at identical
    # nel/norb/nroots, i.e. variationally a different (worse) solution -- while
    # still passing every readback, because "above HF" fell inside the
    # state-average allowance. The scored values survived only because they were
    # already written to logs/benchmark_results.csv; the outputs behind them did
    # not. Worse, the original run had paired beh__s01's two states by CHARACTER
    # (root1 valence, root2 Rydberg) and the replacement re-paired them by energy
    # order, which is the opposite assignment.
    #
    # --force is deliberately explicit: reprocessing a scored spec is sometimes
    # right (the S43 geometry repair required exactly that), but it must be a
    # decision, never a side effect of re-running a batch.
    # SCOPE GUARD. TASK.md: logs/questdb_sc_nevpt2_reference.csv is "551 rows, the
    # arm's entire scope". logs/spec_index.csv holds 556 specs, and 61 of them have
    # NO reference row -- they are table rows the reference CSV does not score
    # (whole molecules in some cases: cuf, cuh, most of cucl). Running one produces
    # a number with nothing to compare it against, and qtools/score.py will refuse
    # it later with "no row for ... -- refusing to invent one".
    #
    # Measured cost of not having this: benzene__s00 was worked through the FULL
    # eight-attempt budget -- eight distinct converger/guess configurations, a
    # not_reproduced verdict, and a long investigation localising the fault to the
    # inactive-virtual block -- before anyone noticed the spec has no reference row
    # at all. The scored benzene specs are s01-s08.
    _ref = os.path.join(QDBM, "logs", "questdb_sc_nevpt2_reference.csv")
    if os.path.exists(_ref):
        import csv as _csv
        with open(_ref) as _f:
            _in_scope = {row["mol_id"] for row in _csv.DictReader(_f)}
        if a.mol_id not in _in_scope:
            raise SystemExit(
                "%s has NO row in logs/questdb_sc_nevpt2_reference.csv, which "
                "TASK.md names as the arm's entire scope. Nothing this run "
                "produces could be scored against it. If the reference CSV is "
                "stale, regenerate it -- do not bypass this." % a.mol_id)

    if not a.force:
        try:
            import csv as _csv
            _br = os.path.join(QDBM, "logs", "benchmark_results.csv")
            if os.path.exists(_br):
                # S188: a row is not the same as a NUMBER. A spec whose only
                # rows are `not_computed` has nothing to overwrite -- there are no
                # outputs those numbers came from, because there are no numbers.
                # Refusing it blocked 33 specs that were recorded not_computed on
                # a stale `nel` limitation and are now submittable; forcing past
                # the guard 33 times would have trained the guard away instead of
                # fixing it.
                _scored = {row["mol_id"] for row in _csv.DictReader(open(_br))
                           if row.get("computed_eV", "").strip()}
                if a.mol_id in _scored:
                    raise SystemExit(
                        "%s is ALREADY SCORED in logs/benchmark_results.csv.\n"
                        "Resubmitting would overwrite the outputs those numbers came "
                        "from. If you really mean to redo it (e.g. a corrected "
                        "control), pass --force and say why in --notes."
                        % a.mol_id)
        except SystemExit:
            raise
        except Exception:                                  # noqa: BLE001
            pass

    from casscf_agent import molecule_setup, state

    r = spec(a.mol_id)
    pub, why = published_nel(r)
    if a.nel is None:
        if pub is None:
            raise SystemExit("%s: no published nel (%s) -- derive it with "
                             "qtools/derive_nel.py and pass --nel explicitly"
                             % (a.mol_id, why or "no matching footnote"))
        a.nel = pub
        nel_src = "PUBLISHED in the docx footnote: %s" % why
    elif pub is not None and pub != a.nel:
        raise SystemExit("%s: --nel %d contradicts the PUBLISHED %d (%s). "
                         "Resolve this before submitting, do not override silently."
                         % (a.mol_id, a.nel, pub, why))
    else:
        nel_src = ("confirmed against the published footnote" if pub == a.nel
                   else "derived; no published footnote for this row")
    mults, nroots, irreps, gnote = blocks(r, a.group, block_labels=a.block_labels)
    src_geom = os.path.join(QDBM, r["geometry"])
    # The SAME repair prep_molecule applies. Patching only prep_molecule was a
    # real bug: this path reads questdb/structures/ directly and OVERWRITES
    # molecules/<mol_id>.xyz, so con/scs ran a corrupt geometry against a guess
    # built on the repaired one -- a 3.9 Eh mismatch that readback 1 caught
    # only because the HF reference had been updated to the repaired molecule.
    import geometry_repair
    data, _grepair = geometry_repair.repair(open(src_geom).read(), src_geom)
    if not data.strip():
        raise SystemExit("geometry %s is empty" % src_geom)

    if a.guess in ("sym", "nat", "rlx"):
        # The MP2 natural orbitals live in g.mp2nat. The g.gbw sitting beside
        # them in the same directory holds the *SCF* orbitals of that job, so
        # reading g.gbw for a "nat" guess silently feeds RHF orbitals under a
        # natural-orbital label -- the run then realises the SCF window and the
        # natural-orbital prediction looks refuted when it was never tested.
        # Caught on formaldehyde/ethylene/cyanoacetylene: window_pattern
        # predicted the published counts from the natural-orbital listing, the
        # runs came back matching the SYM prediction instead, and the two files
        # are the same size so nothing looked wrong.
        fname = "g.gbw" if a.guess == "sym" else "g.mp2nat"
        base = a.mol_id.split("__")[0]
        # S263. A guess is resolved by SEARCHING the molecule's spec directories,
        # and that search used to take whichever sorted first -- which is the
        # bug CLAUDE.md names outright: "Never resolve a missing input file by
        # searching for its name ... nothing in the name says which system the
        # orbitals describe."  Five specs in this arm sit on a SECOND geometry
        # (cyanoacetylene__s04, cyanogen__s03, diazomethane__s07, ketene__s07,
        # nitrosomethane__s06), and for those the first-sorted directory is the
        # wrong STRUCTURE.  Caught in the act on ketene__s07: it has its own
        # guess_nat built from ketene_2.xyz (the fluorescence geometry) and the
        # search handed it ketene__s00's, built from ketene_1.xyz.  The job was
        # submitted and cancelled 40 seconds later; nothing in the rendered input
        # said the orbitals came from a different structure.
        #
        # Two changes, and the second is the one that actually guards it:
        #   * the spec's OWN directory is tried first;
        #   * every candidate's geometry must be BYTE-IDENTICAL to the geometry
        #     this spec is about to run, which is the check CLAUDE.md prescribes
        #     for exactly this failure.  A candidate whose geometry differs is
        #     skipped, and if none survives the run refuses rather than seeding
        #     orbitals from another structure.
        def _same_geom(gdir):
            for x in os.listdir(gdir):
                if x.endswith(".xyz"):
                    try:
                        if io.open(os.path.join(gdir, x), "rb").read() == geom_bytes:
                            return True
                    except Exception:                       # noqa: BLE001
                        pass
            return False

        geom_bytes = io.open(src_geom, "rb").read()
        others = sorted(d for d in os.listdir(os.path.join(QDBM, "runs"))
                        if d.startswith(base + "__") and d != a.mol_id)
        gbw, rejected = None, []
        for d in [a.mol_id] + others:
            gdir = os.path.join(QDBM, "runs", d, "guess_" + a.guess)
            p = os.path.join(gdir, fname)
            if not os.path.exists(p):
                continue
            if not _same_geom(gdir):
                rejected.append(d)
                continue
            gbw = p
            break
        if not gbw:
            raise SystemExit(
                "no guess_%s/%s for %s on THIS spec's geometry (%s)%s"
                % (a.guess, fname, base, os.path.basename(src_geom),
                   ("; rejected for a different geometry: " + ", ".join(rejected))
                   if rejected else ""))
    else:
        gbw = os.path.abspath(a.guess)
        if not os.path.exists(gbw):
            raise SystemExit("%s does not exist" % gbw)

    _RES = resources_for_dim(a.nel, int(r["norb"]))
    meta = dict(
        nel=a.nel, norb=int(r["norb"]), mults=mults, nroots=nroots, irreps=irreps,
        charge=int(r["charge"]), mult_ground=int(r["mult"]),
        basis=r["table_basis"], rel_method="",
        expected_active_elements=[x.strip() for x in a.elements.split(",")],
        grounding_type="questdb_replication", grounded_in=[],
        nprocs=_RES[0], maxcore_mb=_RES[1], mem=_RES[2], partition="shared",
        walltime=(a.walltime or walltime_for_dim(a.nel, int(r["norb"]))),
        max_attempts=8, do_nevpt2=True,
        notes=("QUESTDB spec %s. Space %s -> norb %s; state-average %s; mult %s; "
               "scored state(s) %s. Space/state-average/multiplicity/geometry are "
               "GIVEN CONTROLS (TASK.md), copied not chosen; rule E suspended. "
               "nel=%d (%s). Guess '%s' selected because window_pattern predicts "
               "it realises the published per-irrep counts -- a HYPOTHESIS, so the "
               "realised space is read back from this run's own output before any "
               "energy is believed. Irrep indices from the measured %s map. %s%s"
               % (a.mol_id, r["active_space"], r["norb"], r["state_average"],
                  r["mult"], r["state_labels"], a.nel, nel_src, a.guess, a.group, gnote, a.notes)))

    json.dump(meta, open(os.path.join(QDBM, "molecules", a.mol_id + ".json"), "w"),
              indent=2)
    open(os.path.join(QDBM, "molecules", a.mol_id + ".xyz"), "w").write(data)
    st = molecule_setup.init_state(a.mol_id)
    # S234: NEVER let a rebuilt state reuse an attempt NUMBER that already exists.
    #
    # init_state starts the counter at 1, and the attempt directory is named from
    # it (orchestrator.attempt_dir). Under --force that is actively wrong: the
    # existing attempt_01 is preserved as attempt_01_stale_<epoch>, but if the
    # spec already had an attempt_02 or higher, the NEW run lands in attempt_01
    # and is therefore numerically BELOW an older run. Every tool here takes "the
    # latest attempt" to mean the highest-numbered one -- readback, rank_census,
    # score_nosym, lone_pair_gate -- so they all silently read the OLDER run and
    # report it as the current result. Measured: 16 specs ended up in that state,
    # and an entire batch analysis was performed on the wrong runs before the
    # inversion was noticed.
    #
    # Fix at the source: start past every live attempt directory that exists.
    import glob as _glob, re as _re
    _live = [int(_re.match(r"attempt_(\d+)$", os.path.basename(d)).group(1))
             for d in _glob.glob(os.path.join(QDBM, "runs", a.mol_id, "attempt_*"))
             if _re.match(r"attempt_\d+$", os.path.basename(d))]
    if _live and st.attempt <= max(_live):
        st.attempt = max(_live) + 1
    st.moinp_override = gbw
    # Size %maxcore (and --mem with it) from the CI DIMENSION, per CLAUDE.md's
    # "Size resources by CI DIMENSION, never by root count".
    #
    # Measured need, not a guess: every CAS(12,15) copper spec submitted at the
    # inherited %maxcore 3000 aborted at ZERO macro-iterations with "Not enough
    # memory for NEVPT2" -- cuh__s07, cuh__s08, cuf__s04, cuf__s05 -- while the
    # same molecules' smaller state-averages completed. CLAUDE.md names this
    # exact cause: "A %maxcore inherited unchanged from a small valence job is a
    # common cause of 'Not enough memory for NEVPT2'."
    #
    # The two are raised TOGETHER. %maxcore is PER PROCESS, so nprocs x maxcore
    # must stay inside --mem or a diagnosable ORCA error becomes an opaque SLURM
    # kill. Shared nodes carry 251 GB, so 16 x 8000 MB = 128 GB plus overhead
    # fits comfortably at 144G.
    try:
        n_a = (a.nel + 1) // 2
        n_b = a.nel // 2
        dim = math.comb(int(r["norb"]), n_a) * math.comb(int(r["norb"]), n_b)
    except (ValueError, TypeError):
        dim = 0
    if dim >= 10_000_000 and (st.maxcore_mb or 0) < 8000:
        st.maxcore_mb = 8000
        st.mem = "144G"
        print("   CI dim %s -> %%maxcore 8000 MB, --mem 144G (raised together; "
              "NEVPT2 aborts at the inherited 3000 for spaces this size)" % f"{dim:,}")
    state.save_state(st)
    print("%-16s space %s nel %d norb %s | mults %s nroots %s irreps %s | guess %s"
          % (a.mol_id, space_want(r), a.nel, r["norb"], mults, nroots, irreps,
             os.path.relpath(gbw, QDBM)))
    # S65/S65a: ORCA weights the multiplicity/irrep BLOCKS equally and the roots
    # inside a block share that weight, so a block structure with UNEQUAL root
    # counts gives its roots unequal weight -- while a code that weights every
    # state equally does not. Measured over 468 scored values, classified by the
    # blocks ORCA actually gets rather than by the published irrep tuple:
    #
    #     balanced blocks    n=326   median |residual| 0.0020 eV
    #     unbalanced blocks  n=142   median |residual| 0.0660 eV
    #
    # 33x, on a split unrelated to the chemistry.
    #
    # The obvious explanation -- that QUESTDB weighted every STATE equally while
    # ORCA weights BLOCKS equally -- was tested with `bweight` and REFUTED
    # out-of-sample (S65c). It broke acrolein__s04, which reproduced its
    # published values exactly (0.001) under ORCA's default, and two of three
    # held-out specs landed outside the pre-registered band. Decisively, 30 of
    # the 142 unbalanced values reproduce to within 0.01 eV under the DEFAULT
    # weighting, which a global convention mismatch cannot produce.
    #
    # So the correlation is real and its cause is still open, but it is NOT a
    # keyword to flip, and unbalanced specs are submitted normally. This note
    # stays because the correlation is worth knowing when reading a residual:
    # an unbalanced spec is prior-likelier to land badly, which is a reason to
    # scrutinise its state pairing, not to withhold the run.
    counts = [int(x) for x in str(nroots).split(",") if x.strip()]
    if len(set(counts)) > 1:
        print("   note: blocks nroots=%s are unbalanced (per-root weight %s). Not a "
              "hold -- S65c refuted the weighting explanation; flagged only because "
              "unbalanced specs score worse on average for reasons still unknown."
              % (nroots, "/".join("%.3f" % (1.0 / len(counts) / c) for c in counts)))
    if not a.no_submit:
        p = subprocess.run([sys.executable, os.path.join(QDBM, "code", "submit_attempt.py"),
                            "--mol-id", a.mol_id], capture_output=True, text=True,
                           cwd=QDBM)
        print("   " + (p.stdout.strip().splitlines() or [p.stderr.strip()])[-1])


if __name__ == "__main__":
    main()
