#!/usr/bin/env python3
"""Submit a spec WITHOUT `! UseSym`, for spaces S51 shows symmetry corrupts.

S51: under `! UseSym`, an active space containing no totally-symmetric orbital
(a1 in C2v, ag in D2h) is corrupted -- 23 of 23 converged runs, against 0 of 222
for spaces that do contain one. Removing `UseSym` as the only change restores a
sound energy, and reproduces the published values exactly on the two pilots
(cyanoacetylene__s00: CASSCF 6.5380 vs 6.538; methylenecyclopropene__s00: 4.4713
vs 4.471).

WHAT THIS CHANGES, AND WHY IT IS ONLY SOMETIMES FREE.

The published state-average is specified per irrep. With symmetry ORCA weights
each multiplicity BLOCK equally and the roots inside a block share that weight;
without symmetry all roots of a multiplicity sit in ONE block with equal weight.
Those coincide only when the published average has the SAME number of roots in
every irrep it uses -- e.g. (1,0,1,0) is two blocks at 0.5 with one root each,
which equals two equally-weighted roots. An average like (2,0,0,1) does NOT:
with symmetry its roots carry 0.25/0.25/0.50, and flattening them to 1/3 each
changes the density the orbitals optimise against.

So this script REFUSES an unbalanced average rather than quietly flattening it.
Those specs need explicit per-root `weights[i]`, which requires knowing which
symmetry-free root corresponds to which irrep -- a per-spec judgement, not a
batch operation.

Two costs that apply even when the weighting is equivalent, both recorded on the
result row as `symmetry_dropped_S51`:
  * readback 3 becomes unavailable -- ORCA prints no per-irrep counts without
    symmetry, so the realised space cannot be read back at all. What remains is
    the HF gate, the CI weight, and the occupation profile summing to `nel`.
  * state SELECTION by irrep is gone. The lowest N roots are taken instead of a
    chosen root per irrep, so the target must be identified by CHARACTER --
    degeneracy for Pi/Delta terms, and the CI configuration otherwise.

Usage:
    python qtools/submit_nosym.py <mol_id> [...]
    python qtools/submit_nosym.py --dry-run <mol_id> [...]
"""
from __future__ import annotations

import csv
import json
import os
import subprocess
import sys

QDBM = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def spec(mol_id):
    for r in csv.DictReader(open(os.path.join(QDBM, "logs", "spec_index.csv"))):
        if r["mol_id"] == mol_id:
            return r
    return None


def ground_mult(name):
    """Lowest multiplicity appearing among this molecule's own specs.

    Not a guess about the chemistry: QUESTDB includes the ground state in every
    state-average, so the ground multiplicity necessarily appears in the table.
    """
    ms = [int(r["mult"]) for r in csv.DictReader(open(os.path.join(QDBM, "logs", "spec_index.csv")))
          if r["canonical_name"] == name and r["mult"]]
    return min(ms) if ms else None


# --------------------------------------------------------------------------
# Selection equivalence -- a SECOND condition, independent of weight equivalence.
#
# Measured on allyl__s03 (2026-09-03). That spec passed the weight-equivalence
# check above -- published SA (0,0,1,1) is two irrep blocks at 0.5 with one root
# each, which really does flatten to two equally-weighted roots -- and the nosym
# run came back sound in every other respect: converged, -0.0126 Eh BELOW the HF
# gate (deeper than any symmetric attempt), CI weight 0.92264, and the diffuse
# 3py acceptor finally IN the space at occupation 0.0000, which no symmetric run
# had ever managed. And the target state was still absent: position 3 is zero in
# every configuration of both computed roots, because the lowest B2 state sits
# ABOVE a valence state of another irrep.
#
# The weights were equivalent. The SELECTION was not. Under symmetry "one root in
# B2" takes the lowest B2 state wherever it sits in the overall spectrum; without
# symmetry "nroots 2" takes the two lowest roots full stop. The docstring's
# standing caveat -- identify the target by CHARACTER -- assumes the target is in
# the window to be identified, and identification cannot recover a state that was
# never computed. Adding roots to reach it would resize a control.
#
# The check: rank the spec's target among the SAME-MULTIPLICITY published states
# of its molecule. That rank must fit inside the root count the nosym run
# actually asks for. Necessary, NOT sufficient -- the rank is computed over
# published states only, so an unpublished state sitting below the target would
# push the true rank higher. So a pass here means "not ruled out", and the
# character check on the finished run is still what decides.
#
# Validated against one known-fail and two known-pass cases before use, per
# TASK.md ("never use a classifier before running it against one known-pass and
# one known-fail case"):
#     allyl__s03                  excited-rank 3, 2 roots requested  -> REFUSE (measured absent)
#     cyanoacetylene__s00         excited-rank 1, 2 roots requested  -> allow  (pilot, 6.5380 vs 6.538)
#     methylenecyclopropene__s00  excited-rank 0, 2 roots requested  -> allow  (pilot, 4.4713 vs 4.471)
REFERENCE_CSV = os.path.join(QDBM, "logs", "questdb_sc_nevpt2_reference.csv")


def target_excited_rank(mol_id):
    """(worst rank among this spec's targets, n_comparable_refs) or (None, 0).

    Rank 0 means the lowest published excited state of that multiplicity in the
    SAME STRUCTURE; rank k means k comparable states lie below it.

    The comparison pool is restricted to rows sharing this spec's
    `point_group_labels`, not merely its molecule name. Measured why on
    2026-09-03: cyanoacetylene__s00 (labels "sg,pu,..."-style 4-irrep, linear)
    was ranked 1 because cyanoacetylene__s04 publishes a 3.547 eV state -- but
    s04's state_average is a 2-irrep Cs tuple, i.e. a different structure whose
    states are not in s00's spectrum at all. Pooling them made a known-PASS pilot
    look unreachable. A molecule name is not a spectrum.
    """
    try:
        rows = list(csv.DictReader(open(REFERENCE_CSV)))
    except OSError:
        return None, 0
    mine = [r for r in rows if r["mol_id"] == mol_id]
    if not mine:
        return None, 0
    mol, mult = mine[0]["molecule"], mine[0]["mult"]
    pg = mine[0].get("point_group_labels", "")
    same = [float(r["published_sc_nevpt2_eV"]) for r in rows
            if r["molecule"] == mol and r["mult"] == mult
            and r.get("point_group_labels", "") == pg
            and r["published_sc_nevpt2_eV"]]
    worst = None
    for r in mine:
        if not r["published_sc_nevpt2_eV"]:
            continue
        v = float(r["published_sc_nevpt2_eV"])
        rank = sum(1 for x in same if x < v - 1e-9)
        worst = rank if worst is None else max(worst, rank)
    return worst, len(same)


def check_selection_equivalent(mol_id, n_excited_roots):
    """Raise SystemExit unless the target fits inside `n_excited_roots` EXCITED roots.

    `n_excited_roots` is the count of roots ABOVE the ground state that the
    flattened window will compute -- not the raw root count. Measured why on
    2026-09-03: benzoquinone__s01's published SA (1,0,...,1,0,0) is two irrep
    blocks of one root each, and one of those blocks HOLDS THE GROUND STATE, so
    `nroots 2` buys exactly one excited root and reaches excited-rank 0 only. Its
    target is rank 1. The run came back sound -- converged, -0.1166 Eh below a
    gate its symmetric attempts had missed by +3.86 Eh -- and computed the wrong
    state. Counting the ground root as if it could carry a target is an
    off-by-one that costs a job and produces a plausible number.
    """
    rank, n_refs = target_excited_rank(mol_id)
    if rank is None:
        return
    if rank >= n_excited_roots:
        raise SystemExit(
            "%s: WEIGHT-equivalent but not SELECTION-equivalent. Its target ranks %d among the %d "
            "published states of the same molecule, multiplicity AND point group, so it is the #%d "
            "excited state -- but the flattened window computes only %d excited root(s), reaching "
            "ranks 0..%d. Under symmetry the irrep block picks that state wherever it sits; without "
            "symmetry the lowest roots are taken and the target is not computed. Measured on "
            "allyl__s03 and benzoquinone__s01. Adding roots would resize a control."
            % (mol_id, rank, n_refs, rank + 1, n_excited_roots, n_excited_roots - 1))


def plan(mol_id):
    """-> (mults, nroots, note, extra_casscf_line) or raises SystemExit."""
    r = spec(mol_id)
    if not r:
        raise SystemExit("%s: no spec_index row" % mol_id)
    sp = r["active_space"]
    if not sp or int(sp.split(",")[0]) != 0:
        raise SystemExit("%s: space %r HAS a totally-symmetric orbital -- S51 does not "
                         "apply and symmetry should be kept" % (mol_id, sp))
    counts = [int(x) for x in r["state_average"].split(",")]
    nz = [c for c in counts if c > 0]
    if len(set(nz)) > 1:
        raise SystemExit(
            "%s: published state-average %s is UNBALANCED across irreps (%s). Dropping "
            "symmetry would flatten per-root weights from %s to equal, which changes the "
            "averaged density. Needs explicit weights[i]; not a batch case."
            % (mol_id, r["state_average"], nz,
               "/".join("%.2f" % (1.0 / len(nz) / c) for c in nz)))
    if len(nz) == 1:
        raise SystemExit(
            "%s: published state-average %s uses a SINGLE irrep. Without symmetry the "
            "lowest %d roots span every irrep and nothing labels which is which -- a CI "
            "configuration gives excitation RANK, not symmetry. Measured on borole__s00/s01, "
            "both NOT_COMPUTED. Needs symmetry, which corrupts this space, so it is not "
            "reachable within the stated controls."
            % (mol_id, r["state_average"], nz[0]))

    total = sum(nz)
    mult = int(r["mult"])

    # A target multiplicity ABOVE the molecule's ground needs the ground block in
    # the SAME job, or the reported gaps are measured from the lowest root of the
    # target multiplicity rather than from the ground state (CLAUDE.md: "a
    # triplet-only block reports gaps from its own lowest triplet"). Symmetry did
    # not change that requirement, so dropping symmetry must not drop the block.
    #
    # It does change the WEIGHTS. With symmetry a 1+1+1 three-block average gives
    # every root 1/3. Collapsing the target's irrep blocks into one leaves two
    # blocks -- ground and target -- which ORCA weights 0.5/0.5, so the target's
    # roots would fall to 0.25 each. `bweight` proportional to root count restores
    # 1/3 per root, which is what the published averaging actually was.
    gm = ground_mult(r["canonical_name"])
    if gm is not None and mult != gm:
        note = ("published SA %s = %d irrep blocks with %d root each, plus the ground "
                "block -> mult %d,%d with %d,%d roots and bweight 1,%d to keep every "
                "root at 1/%d as under symmetry"
                % (r["state_average"], len(nz), nz[0], gm, mult, 1, total, total, total + 1))
        check_selection_equivalent(mol_id, total)  # ground is a separate block
        return "%d,%d" % (gm, mult), "1,%d" % total, note, "bweight 1,%d" % total

    note = ("published SA %s = %d irrep blocks with %d root each -> %d equally-weighted "
            "roots without symmetry (weight-equivalent)"
            % (r["state_average"], len(nz), nz[0], total))
    check_selection_equivalent(mol_id, total - 1)  # one of these roots IS the ground
    return str(mult), str(total), note, None


def _sibling_blocks(name):
    """extra_input_blocks from any already-configured spec of this molecule."""
    for r in csv.DictReader(open(os.path.join(QDBM, "logs", "spec_index.csv"))):
        if r["canonical_name"] != name:
            continue
        p = os.path.join(QDBM, "runs", r["mol_id"], "state.json")
        if not os.path.exists(p):
            continue
        try:
            b = json.load(open(p)).get("extra_input_blocks")
        except Exception:                                  # noqa: BLE001
            continue
        if b:
            return b
    return None


def _seed_state(mol_id):
    """Create a minimal state.json for a symmetry-free run. -> bool."""
    r = spec(mol_id)
    if not r:
        return False
    import submit_spec as SS
    try:
        nel, why = SS.published_nel(r)
    except Exception:                                      # noqa: BLE001
        nel = None
    if nel is None:
        print("    %s: no published nel -- derive it and pass --nel to submit_spec first" % mol_id)
        return False
    # the guess file: reuse whatever the molecule's first spec prepped
    idx = [x for x in csv.DictReader(open(os.path.join(QDBM, "logs", "spec_index.csv")))
           if x["canonical_name"] == r["canonical_name"]]
    first = sorted(x["mol_id"] for x in idx)[0]
    guess = os.path.join(QDBM, "runs", first, "guess_nat", "g.mp2nat")
    if not os.path.exists(guess):
        print("    %s: no prepped guess at %s" % (mol_id, guess))
        return False
    src = os.path.join(QDBM, r["geometry"])
    import geometry_repair
    data, _ = geometry_repair.repair(open(src).read(), src)
    os.makedirs(os.path.join(QDBM, "runs", mol_id), exist_ok=True)
    open(os.path.join(QDBM, "molecules", mol_id + ".xyz"), "w").write(data)
    # Seed by COPYING a sibling spec's state.json and overriding only what
    # differs, rather than assembling fields one at a time.
    #
    # Assembling from the spec row alone reproduced only what the spec row knows,
    # and every template field with a NON-EMPTY DEFAULT then quietly meant
    # something else. Four separate fields had to be added after the fact, each
    # after a failure: `rel_method` (silently enabled the DKH Hamiltonian, S57),
    # `extra_input_blocks` (lost a molecule-level PCD fix, S58b), `mult_ground`
    # (declared a triplet geometry, S61c), and `walltime` (defaulted to one hour
    # and SLURM killed the job, S64). Copying a sibling inherits every field the
    # pipeline already exercises, so only genuinely spec-specific values need
    # setting -- and a fifth such field cannot bite.
    sib = None
    for x in idx:
        q = os.path.join(QDBM, "runs", x["mol_id"], "state.json")
        if x["mol_id"] != mol_id and os.path.exists(q):
            try:
                cand = json.load(open(q))
            except Exception:                              # noqa: BLE001
                continue
            if cand.get("walltime") and cand.get("mult_ground") is not None:
                sib = cand
                break
    st = dict(sib) if sib else {}
    st.update({
        "mol_id": mol_id, "status": "running", "attempt": 0, "max_attempts": 8,
        "current_job_id": None,
        "active_space": {"nel": int(nel), "norb": int(r["norb"])},
        "charge": int(r["charge"]),
        "irreps": None, "mults": None, "nroots": None,
        "expected_active_elements": r["elements"].split(","),
        "grounding_type": "questdb_replication", "grounded_in": [],
        "last_gbw": guess, "actions_tried": ["initial"],
        "energy_history": [], "active_space_history": [], "diagnosis_history": [],
        "best_converged_gbw": None, "best_converged_energy": None,
        "best_converged_active_space": None,
        "rel_method": "",
        "extra_input_blocks": _sibling_blocks(r["canonical_name"]),
        "extra_casscf_lines": [], "casscf_maxiter": None,
        "mult_ground": min(int(x["mult"]) for x in idx
                           if x["canonical_name"] == r["canonical_name"] and x["mult"]),
        "notes": "seeded by qtools/submit_nosym.py for a symmetry-free run (S51), "
                 "copied from a sibling spec's state.json; nel %d %s"
                 % (int(nel), (why or "")[:80]),
    })
    if not st.get("walltime"):
        st["walltime"] = "06:00:00"
    json.dump(st, open(os.path.join(QDBM, "runs", mol_id, "state.json"), "w"), indent=2)
    return True


def main(argv):
    dry = "--dry-run" in argv
    ids = [a for a in argv[1:] if not a.startswith("-")]
    for mid in ids:
        try:
            mults, nroots, note, extra = plan(mid)
        except SystemExit as e:
            print("SKIP %s" % e)
            continue
        p = os.path.join(QDBM, "runs", mid, "state.json")
        if not os.path.exists(p):
            # Build it here rather than routing through submit_spec.
            #
            # submit_spec refuses any spec whose multiplicity is above the
            # molecule's ground unless it can read the GROUND BLOCK's IRREP from
            # a converged run. That guard is right for the symmetry path and
            # inapplicable here: without `! UseSym` a ground block is just
            # `mult <ground>` with one root and carries no irrep at all. Worse,
            # the guard can never be satisfied for these molecules, because their
            # only converged runs ARE symmetry-free and so print no irreps.
            if not _seed_state(mid):
                print("SKIP %s: could not seed state.json" % mid)
                continue
        d = json.load(open(p))
        d["irreps"] = None
        d["mults"] = mults
        d["nroots"] = nroots
        d["extra_casscf_lines"] = [extra] if extra else []
        d.setdefault("actions_tried", []).append("drop_UseSym_S51")
        d["current_job_id"] = None
        d["status"] = "running"
        d["notes"] = (d.get("notes") or "") + (
            " | drop UseSym per S51: this space has no totally-symmetric orbital, which "
            "corrupts the CASSCF under symmetry (23 of 23 such runs). %s. Costs: readback 3 "
            "is unavailable without symmetry, and the target must be identified by character "
            "rather than selected by irrep." % note)
        print("%-30s mult %s nroots %s   (%s)" % (mid, mults, nroots, note))
        if dry:
            continue
        json.dump(d, open(p, "w"), indent=2)
        out = subprocess.run([sys.executable, os.path.join(QDBM, "code", "submit_attempt.py"),
                              "--mol-id", mid], capture_output=True, text=True)
        print("    " + (out.stdout.strip().splitlines() or ["(no output)"])[-1])
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
