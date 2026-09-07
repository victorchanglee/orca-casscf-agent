#!/usr/bin/env python3
"""The ONE place a computed value gets written into benchmark_results.csv.

S251. This exists because of a bug, and the bug is worth stating plainly so the
module is not "simplified" back into it. Scoring thioacetone__s02 I used a dict
keyed on (mol_id, method) with a "don't overwrite an existing value" guard:

    sc = {('thioacetone__s02','SA-CASSCF'): 6.8592}
    if k in sc and not row['computed_eV'].strip():   # <-- the trap
        row['computed_eV'] = ...

That spec has TWO reference states of the same multiplicity and method. The
pi->pi* rows were already filled with 6.8592, so the guard protected nothing --
it silently REDIRECTED the value into the only empty rows of that (mol_id,
method), which belonged to a DIFFERENT state, the 1A1(n,3py) Rydberg. One
computed root ended up scored against two references, with residuals -0.082 and
+0.614. CLAUDE.md forbids exactly this: a reference with no like-character
computed counterpart is NOT_COMPUTED and is never matched to something else.

Nothing about the chemistry was wrong. The whole failure was in throwaway Python
written to write a couple of numbers -- which is the class CLAUDE.md says every
false verdict in a past scoring pass belonged to, and why it asks for one reused
scoring module instead of a fresh script per checkpoint.

So this module enforces three things a hand-rolled loop keeps getting wrong:

  1. A row is addressed by (mol_id, state_label, method). All three. A key
     missing state_label cannot express "this state, not that one".
  2. The same computed value may not be attached to two different state_labels
     of the same (mol_id, method). That is the double-count above, and it is
     refused rather than warned about.
  3. An existing value is never silently replaced or silently skipped. Either
     is a decision the caller must make explicitly.

Usage:
    import score
    score.record("cuh__s09", "2Sigma+", "SA-CASSCF", 2.7989, outcome="matched")
    python qtools/score.py --self-test
"""
from __future__ import annotations

import contextlib
import csv
import fcntl
import os
import shutil
import sys
import time

QDBM = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
RESULTS = os.path.join(QDBM, "logs", "benchmark_results.csv")


@contextlib.contextmanager
def _exclusive(path=None):
    """Hold an exclusive lock across a read-modify-write of the results file.

    `record`/`retract` read the WHOLE file, mutate one row, and rewrite the
    whole file. With two agents working the sweep from opposite ends of the
    mol_id list that is a lost-update race: both read, both rewrite, and the
    slower writer's rows vanish with no error anywhere. The failure is silent
    and only shows up as a scored count that stopped matching.

    Locking the shared file is the fix rather than giving each agent its own
    results CSV, because `_duplicate_owner` can only refuse the S251
    double-count against rows it can SEE -- split files would defeat the
    guard that exists to stop one computed value being paired with two
    references.
    """
    p = (path or RESULTS) + ".lock"
    fd = os.open(p, os.O_CREAT | os.O_RDWR, 0o644)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX)
        yield
    finally:
        os.close(fd)          # releases the lock

# Values equal to within this are "the same computed state" for the duplicate
# check. Not an accuracy threshold -- purely a float-identity tolerance, since
# the same root written twice can differ in the last printed digit.
SAME_VALUE_EV = 1e-6


class ScoringRefused(Exception):
    """Raised instead of writing something CLAUDE.md forbids."""


def _rows(path=None):
    p = path or RESULTS
    with open(p) as f:
        rdr = csv.DictReader(f)
        return list(rdr.fieldnames), list(rdr)


def _write(hdr, rows, path=None):
    p = path or RESULTS
    with open(p, "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=hdr, lineterminator="\n")
        w.writeheader()
        w.writerows(rows)


def find(rows, mol_id, state_label, method):
    """-> the single matching row, or None. Never returns a near-miss."""
    hit = [r for r in rows if r["mol_id"] == mol_id
           and r["state_label"] == state_label and r["method"] == method]
    if len(hit) > 1:
        raise ScoringRefused(
            "%s / %s / %s matches %d rows -- ambiguous, refusing to guess"
            % (mol_id, state_label, method, len(hit)))
    return hit[0] if hit else None


def _duplicate_owner(rows, mol_id, state_label, method, value):
    """Which OTHER state of this (mol_id, method) already holds this value?"""
    for r in rows:
        if r["mol_id"] != mol_id or r["method"] != method:
            continue
        if r["state_label"] == state_label:
            continue
        v = (r.get("computed_eV") or "").strip()
        if not v:
            continue
        try:
            if abs(float(v) - float(value)) <= SAME_VALUE_EV:
                return r["state_label"]
        except ValueError:
            continue
    return None


def record(mol_id, state_label, method, value, outcome="matched",
           replace=False, path=None, backup=True):
    """Write one computed value. -> dict describing what changed.

    Refuses (ScoringRefused) if the row does not exist, if the value is already
    scored against a different state of the same molecule and method, or if a
    value is already present and `replace` was not requested.

    The read-modify-write is serialised (see `_exclusive`) so two agents
    scoring at once cannot lose each other's rows.
    """
    with _exclusive(path):
        return _record_locked(mol_id, state_label, method, value, outcome,
                              replace, path, backup)


def _record_locked(mol_id, state_label, method, value, outcome="matched",
                   replace=False, path=None, backup=True):
    hdr, rows = _rows(path)
    row = find(rows, mol_id, state_label, method)
    if row is None:
        raise ScoringRefused("no row for %s / %s / %s -- refusing to invent one"
                             % (mol_id, state_label, method))

    other = _duplicate_owner(rows, mol_id, state_label, method, value)
    if other is not None:
        raise ScoringRefused(
            "%s: %.4f is ALREADY scored against state %r for method %s. One "
            "computed state cannot be paired with two references (CLAUDE.md: a "
            "reference with no like-character computed counterpart is "
            "NOT_COMPUTED, never matched to something else). If %r is genuinely "
            "the better pairing, retract the other row first and say why."
            % (mol_id, float(value), other, method, state_label))

    prev = (row.get("computed_eV") or "").strip()
    if prev and not replace:
        raise ScoringRefused(
            "%s / %s / %s already holds %s. Pass replace=True and record the "
            "reason -- a silent skip is how a value lands on the wrong state."
            % (mol_id, state_label, method, prev))

    pub = (row.get("questdb_published_eV") or "").strip()
    row["computed_eV"] = "%.4f" % float(value)
    if pub:
        row["residual_vs_questdb"] = "%+.4f" % (float(value) - float(pub))
    tbe = (row.get("tbe_eV") or "").strip()
    if tbe:
        try:
            row["residual_vs_tbe"] = "%+.4f" % (float(value) - float(tbe))
        except ValueError:
            pass
    row["outcome"] = outcome

    if backup and path is None:
        shutil.copy(RESULTS, RESULTS + ".bak_score_%d" % int(time.time()))
    _write(hdr, rows, path)
    return {"mol_id": mol_id, "state_label": state_label, "method": method,
            "computed_eV": row["computed_eV"], "published": pub,
            "residual": row.get("residual_vs_questdb"), "outcome": outcome,
            "replaced": prev or None}


def retract(mol_id, state_label, method, path=None, backup=True):
    """Clear a value written in error. -> the value that was removed."""
    with _exclusive(path):
        return _retract_locked(mol_id, state_label, method, path, backup)


def _retract_locked(mol_id, state_label, method, path=None, backup=True):
    hdr, rows = _rows(path)
    row = find(rows, mol_id, state_label, method)
    if row is None:
        raise ScoringRefused("no row for %s / %s / %s" % (mol_id, state_label, method))
    prev = (row.get("computed_eV") or "").strip()
    row["computed_eV"] = ""
    row["residual_vs_questdb"] = ""
    row["residual_vs_tbe"] = ""
    row["outcome"] = "not_computed"
    if backup and path is None:
        shutil.copy(RESULTS, RESULTS + ".bak_score_%d" % int(time.time()))
    _write(hdr, rows, path)
    return prev


def audit(path=None):
    """Sweep-wide: any computed value attached to >1 state of one (mol,method)."""
    _hdr, rows = _rows(path)
    seen = {}
    bad = []
    for r in rows:
        v = (r.get("computed_eV") or "").strip()
        if not v:
            continue
        k = (r["mol_id"], r["method"], v)
        seen.setdefault(k, set()).add(r["state_label"])
    for k, labels in seen.items():
        if len(labels) > 1:
            bad.append((k[0], k[1], k[2], sorted(labels)))
    return bad


def self_test():
    import tempfile
    fails = 0
    hdr = ["mol_id", "spec", "state_label", "method", "computed_eV",
           "questdb_published_eV", "tbe_eV", "residual_vs_questdb",
           "residual_vs_tbe", "outcome"]

    def fixture():
        fd, p = tempfile.mkstemp(suffix=".csv")
        os.close(fd)
        rows = [
            # The real shape that caused the bug: two states, same molecule,
            # same method, one already scored.
            dict(zip(hdr, ["m__s00", "s00", "A(pi_pi*)", "SA-CASSCF", "6.8592",
                           "6.941", "", "-0.082", "", "reproduced_marginal"])),
            dict(zip(hdr, ["m__s00", "s00", "B(n_3py)", "SA-CASSCF", "",
                           "6.245", "", "", "", "not_computed"])),
            dict(zip(hdr, ["m__s00", "s00", "B(n_3py)", "SC-NEVPT2", "",
                           "6.565", "", "", "", "not_computed"])),
        ]
        with open(p, "w", newline="") as f:
            w = csv.DictWriter(f, fieldnames=hdr, lineterminator="\n")
            w.writeheader(); w.writerows(rows)
        return p

    # KNOWN-WRONG: the exact double-count. Must be REFUSED.
    p = fixture()
    try:
        record("m__s00", "B(n_3py)", "SA-CASSCF", 6.8592, path=p, backup=False)
        print("FAIL the double-count was ACCEPTED -- this is the S251 bug")
        fails += 1
    except ScoringRefused as e:
        if "ALREADY scored" not in str(e):
            print("FAIL refused for the wrong reason: %s" % e); fails += 1
    os.unlink(p)

    # KNOWN-CORRECT: a genuinely new value for that state must go through, and
    # must land on the row addressed, not on any other.
    p = fixture()
    out = record("m__s00", "B(n_3py)", "SA-CASSCF", 6.1000, path=p, backup=False)
    _h, rows = _rows(p)
    tgt = find(rows, "m__s00", "B(n_3py)", "SA-CASSCF")
    oth = find(rows, "m__s00", "A(pi_pi*)", "SA-CASSCF")
    if tgt["computed_eV"] != "6.1000":
        print("FAIL value did not land on the addressed row: %r" % tgt); fails += 1
    if oth["computed_eV"] != "6.8592":
        print("FAIL an unrelated row was modified: %r" % oth); fails += 1
    if out["residual"] != "-0.1450":
        print("FAIL residual wrong: %r (expected -0.1450)" % out["residual"]); fails += 1
    os.unlink(p)

    # Overwriting an existing value must be refused unless asked for.
    p = fixture()
    try:
        record("m__s00", "A(pi_pi*)", "SA-CASSCF", 1.234, path=p, backup=False)
        print("FAIL silently overwrote an existing value"); fails += 1
    except ScoringRefused:
        pass
    r2 = record("m__s00", "A(pi_pi*)", "SA-CASSCF", 1.234, replace=True,
                path=p, backup=False)
    if r2["replaced"] != "6.8592":
        print("FAIL replace did not report the prior value: %r" % r2); fails += 1
    os.unlink(p)

    # A row that does not exist must never be invented.
    p = fixture()
    try:
        record("m__s00", "NO_SUCH_STATE", "SA-CASSCF", 1.0, path=p, backup=False)
        print("FAIL invented a row for a state with no reference"); fails += 1
    except ScoringRefused:
        pass
    os.unlink(p)

    # retract must clear the value AND its residual, not just the value.
    p = fixture()
    got = retract("m__s00", "A(pi_pi*)", "SA-CASSCF", path=p, backup=False)
    _h, rows = _rows(p)
    r = find(rows, "m__s00", "A(pi_pi*)", "SA-CASSCF")
    if got != "6.8592" or r["computed_eV"] or r["residual_vs_questdb"] or r["outcome"] != "not_computed":
        print("FAIL retract left the row dirty: %r" % r); fails += 1
    os.unlink(p)

    # The live file must be clean right now.
    live = audit()
    if live:
        print("FAIL live benchmark_results.csv has %d duplicate pairing(s): %s"
              % (len(live), live[:3]))
        fails += 1

    print("score self-test: %s" % ("all checks pass" if not fails else "%d FAILURES" % fails))
    return fails


if __name__ == "__main__":
    if "--audit" in sys.argv:
        bad = audit()
        print("duplicate pairings: %d" % len(bad))
        for b in bad:
            print("   %s %s = %s -> %s" % b)
        sys.exit(1 if bad else 0)
    sys.exit(self_test())
