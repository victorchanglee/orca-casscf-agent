# `logs/spec_refspace.csv` was truncated to its header, and restored

**Found** 2026-09-04, while looking up the published state-average for `n2+__s05`.

## What was wrong

The working copy held **1 line** — the header alone. `git show
HEAD:questdb/logs/spec_refspace.csv` holds **572**. Every row of published
active-space / state-average / footnote metadata was gone.

Restored with `git show HEAD:... > logs/spec_refspace.csv` (572 lines back).
The truncated copy is preserved at `logs/spec_refspace.csv.bak-truncated-2026-09-04`
rather than deleted, so the failure can still be examined.

## How it went unnoticed, which is the part worth recording

It produced no error anywhere. It produced a *plausible answer*: a query I ran
this tick to find unstarted specs read `mol_id` values out of this file and
printed

    total unstarted: 0

which I read as "the queue is fully started" when it actually meant "the file I
asked has nothing to say". CLAUDE.md's rule covers this exactly — *never treat
an empty grep as an answer without confirming the search path exists* — and the
`ls` it prescribes would have shown a 1-line file immediately. A file that is
present, readable, correctly formatted and **empty of rows** defeats every check
except looking at its length.

It also silently degraded a chemistry decision. `n2+__s05`'s attempt-5 verdict
committed the next attempt to a guess-stage rotation on the argument that "which
orbitals fill each irrep is still free". The footnote in this file says *"Using
reference ( 9 e, 8 o) full valence active space"* — a full valence space has no
orbital freedom left, so the lever was inapplicable, and the entry could not
have been written that way with the file intact.

## Guard

Row counts, checked against git, for the four metadata files this arm reads:

| file | rows expected (git HEAD) |
| --- | --- |
| `logs/spec_index.csv` | 557 |
| `logs/spec_states.csv` | 626 |
| `logs/spec_refspace.csv` | 572 |
| `logs/reference_table.csv` | see git |

    for f in spec_index spec_states spec_refspace; do
      printf "%-18s working %-6s git %s\n" $f \
        "$(wc -l < logs/$f.csv)" \
        "$(git -C .. show HEAD:questdb/logs/$f.csv | wc -l)"
    done

A working copy **shorter** than git for any of these is data loss, not an edit.
