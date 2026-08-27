#!/usr/bin/env python3
"""Restore `state.attempt` after `submit_spec.py --force` resets it.

S213/S215. Reopening a spec with `--force` is the correct way to give an
unearned `not_computed` another attempt (TASK.md step 3), and it is careful with
data: the previous run is PRESERVED as `attempt_NN_stale_<epoch>` rather than
overwritten. But it also rebuilds `state.json` from the spec, which sets
`attempt` back to 1 and `actions_tried` back to `['initial']`.

That matters for two reasons, and neither is cosmetic:

  * TASK.md counts attempts against a budget of 8 and says a spec is finished
    only when "attempt 8 has genuinely run and failed". A counter reset to 1
    silently buys the spec seven extra attempts it has already partly spent.
  * CLAUDE.md says plainly: "Never restart the attempt counter". A later reader
    seeing `attempt: 1` on a spec with four stale directories will conclude it
    was barely tried.

So the true attempt count is the number of attempt directories on disk, stale
and live together. That is a FACT ON DISK, which is why it is used here instead
of trying to remember what the counter was before the reset.

This repairs bookkeeping ONLY. It never touches a `.gbw`, an input, or a result,
and it never lowers a counter -- if `state.attempt` is already at or above the
directory count, the spec is left alone (a spec can legitimately have a higher
counter than directories if an infrastructure failure was retried without
incrementing, which CLAUDE.md explicitly allows).

Usage:  python qtools/fix_attempt_counter.py <mol_id> [...]
        python qtools/fix_attempt_counter.py --all
        python qtools/fix_attempt_counter.py --self-test
"""
from __future__ import annotations

import glob
import json
import os
import re
import sys

QDBM = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

LIVE = re.compile(r"^attempt_\d+$")
STALE = re.compile(r"^attempt_\d+_stale_\d+$")


def counts(mol_id, root=None):
    """-> (n_live, n_stale) attempt directories for this spec."""
    d = os.path.join(root or QDBM, "runs", mol_id)
    live = stale = 0
    for p in glob.glob(os.path.join(d, "attempt_*")):
        b = os.path.basename(p)
        if LIVE.match(b):
            live += 1
        elif STALE.match(b):
            stale += 1
    return live, stale


def fix(mol_id, root=None, apply=True):
    """-> (old, new, note). new == old means nothing was changed."""
    base = root or QDBM
    p = os.path.join(base, "runs", mol_id, "state.json")
    if not os.path.exists(p):
        return None, None, "no state.json"
    s = json.load(open(p))
    live, stale = counts(mol_id, base)
    total = live + stale
    try:
        old = int(s.get("attempt"))
    except (TypeError, ValueError):
        old = 0
    # Never LOWER a counter: an infra retry legitimately leaves attempt >= dirs.
    if total <= old:
        return old, old, "already %d >= %d dirs" % (old, total)
    if apply:
        s["attempt"] = total
        acts = s.get("actions_tried") or []
        if "counter_restored_after_force" not in acts:
            acts = acts + ["counter_restored_after_force"]
            s["actions_tried"] = acts
        s["notes"] = (s.get("notes") or "") + (
            "\n\n[fix_attempt_counter] submit_spec --force rebuilt state.json and reset "
            "attempt to %d; corrected to %d = %d live + %d preserved (attempt_*_stale_*) "
            "attempt directories. Nothing was destroyed -- the earlier run's output is on "
            "disk under the stale name. Recorded so the 8-attempt budget stays honest and "
            "a later reader does not read a reset counter as 'barely tried'."
            % (old, total, live, stale))
        json.dump(s, open(p, "w"), indent=2)
    return old, total, "%d live + %d stale" % (live, stale)


def self_test():
    import tempfile, shutil
    fails = 0
    root = tempfile.mkdtemp()

    def mk(mol, live, stale, attempt):
        d = os.path.join(root, "runs", mol)
        os.makedirs(d, exist_ok=True)
        for i in range(1, live + 1):
            os.makedirs(os.path.join(d, "attempt_%02d" % i), exist_ok=True)
        for i in range(stale):
            os.makedirs(os.path.join(d, "attempt_01_stale_%d" % (1700000000 + i)), exist_ok=True)
        json.dump({"mol_id": mol, "attempt": attempt},
                  open(os.path.join(d, "state.json"), "w"))

    # KNOWN-WRONG: the exact --force shape -- one live, one preserved, counter reset to 1.
    mk("reset", 1, 1, 1)
    old, new, _ = fix("reset", root)
    if (old, new) != (1, 2):
        print("FAIL reset case: %s -> %s, expected 1 -> 2" % (old, new)); fails += 1
    # and it must be idempotent -- running twice must not keep inflating it
    old2, new2, _ = fix("reset", root)
    if new2 != 2:
        print("FAIL not idempotent: second run gave %s" % new2); fails += 1

    # KNOWN-CORRECT: a healthy spec must be left completely alone.
    mk("healthy", 3, 0, 3)
    old, new, _ = fix("healthy", root)
    if (old, new) != (3, 3):
        print("FAIL healthy spec altered: %s -> %s" % (old, new)); fails += 1

    # MUST NEVER LOWER: infra retries can leave attempt above the directory count.
    mk("infra", 2, 0, 5)
    old, new, _ = fix("infra", root)
    if new != 5:
        print("FAIL counter lowered from 5 to %s" % new); fails += 1

    # A stale dir alone (no live yet) still counts.
    mk("staleonly", 0, 2, 1)
    _o, n, _ = fix("staleonly", root)
    if n != 2:
        print("FAIL stale-only case gave %s, expected 2" % n); fails += 1

    # The stale regex must not swallow an ordinary live dir, or every count is wrong.
    if LIVE.match("attempt_01_stale_1700000000"):
        print("FAIL LIVE regex matches a stale dir"); fails += 1
    if STALE.match("attempt_01"):
        print("FAIL STALE regex matches a live dir"); fails += 1

    shutil.rmtree(root, ignore_errors=True)
    print("self-test: %s" % ("all checks pass" if not fails else "%d FAILURES" % fails))
    return fails


def main(argv):
    ids = [a for a in argv[1:] if not a.startswith("-")]
    if "--all" in argv:
        ids = sorted(os.path.basename(os.path.dirname(p))
                     for p in glob.glob(os.path.join(QDBM, "runs", "*", "state.json")))
    changed = 0
    for m in ids:
        old, new, note = fix(m)
        if old is None:
            continue
        if new != old:
            changed += 1
            print("   %-30s attempt %s -> %s   (%s)" % (m, old, new, note))
    print("   --- %d counter(s) restored over %d spec(s)" % (changed, len(ids)))
    return 0


if __name__ == "__main__":
    sys.exit(self_test() if "--self-test" in sys.argv else main(sys.argv))
