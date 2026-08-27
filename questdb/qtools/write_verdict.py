#!/usr/bin/env python3
"""Assemble runs/<mol_id>/verdict.md from what was actually recorded.

TASK.md requires a verdict per molecule+spec, not just a decisions.csv row.
This does NOT invent narrative: every section is populated from a file already
on disk --

  spec definition    logs/spec_index.csv (active space, state-average, mult,
                     basis, geometry, footnote text, state labels)
  attempt history    logs/decisions.csv, quoted verbatim, including rejected
                     attempts and the reason each was rejected
  readbacks          qtools/readback.py run against the accepted attempt's
                     own output, so the numbers in the verdict are the ones
                     ORCA printed
  scored result      logs/benchmark_results.csv

Where a spec has no recorded decision the verdict says so rather than
supplying a plausible one. A verdict that reads better than the evidence
supports is worse than a thin one.

Usage:  python qtools/write_verdict.py <mol_id> [...]
        python qtools/write_verdict.py --all-scored
"""
from __future__ import annotations

import csv
import os
import re
import subprocess
import sys

QDBM = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def load(name):
    p = os.path.join(QDBM, "logs", name)
    return list(csv.DictReader(open(p))) if os.path.exists(p) else []


def accepted_attempt(mol_id):
    """Highest attempt number with an output file, or None if never run.

    A spec can be scored with NO run directory at all: 35 of them are recorded
    entirely as `not_computed` -- the reference state exists, nothing was
    computed for it, and the row keeps coverage honest rather than silently
    omitting it. Those still deserve a verdict saying so; they used to raise
    FileNotFoundError here and abort the whole --all-scored pass.
    """
    d = os.path.join(QDBM, "runs", mol_id)
    if not os.path.isdir(d):
        return None
    ns = sorted(int(x.split("_")[1]) for x in os.listdir(d)
                if x.startswith("attempt_") and
                os.path.exists(os.path.join(d, x, mol_id + ".out")))
    return ns[-1] if ns else None


def write(mol_id):
    specs = {r["mol_id"]: r for r in load("spec_index.csv")}
    deviation = ""
    if mol_id not in specs:
        # A deliberate deviation spec (e.g. ch2o+__s00b) has no spec_index row
        # of its own: it exists precisely because the published cell could not
        # be run as printed. Fall back to the row it derives from and SAY so,
        # rather than skipping it -- an unrecorded deviation is worse than a
        # thin verdict, and TASK.md wants a verdict per molecule+spec.
        base = mol_id.rstrip("abcdefghij")
        if base in specs:
            s = specs[base]
            deviation = base
        else:
            print("%s: not in spec_index and no base row found" % mol_id)
            return
    else:
        s = specs[mol_id]
    bench = [r for r in load("benchmark_results.csv") if r["mol_id"] == mol_id]
    decs = [r for r in load("decisions.csv") if r["mol_id"] == mol_id]
    att = accepted_attempt(mol_id)

    rb = ""
    if att:
        p = subprocess.run([sys.executable, os.path.join(QDBM, "qtools", "readback.py"),
                            mol_id, str(att)], capture_output=True, text=True)
        rb = p.stdout.strip()

    L = []
    A = L.append
    outcome = bench[0]["outcome"] if bench else "in progress"
    A("# %s — QUESTDB replication — **%s**\n" % (mol_id, outcome))

    A("## Spec definition\n")
    if deviation:
        A("> **This is a documented DEVIATION spec, not a published row.** It "
          "derives from `%s`, whose printed recipe could not be run as given; "
          "the deviation and its reason are in the attempt log below, and its "
          "result is recorded under outcome `deviation_documented` — never as "
          "a reproduction.\n" % deviation)
    A("Source: `questdb/cas/docx/%s_mrpt.docx`, table %s (%s / **%s**)."
      % (s["canonical_name"], s["docx_table"], s["table_method"], s["table_basis"]))
    A("Scored state(s): `%s`\n" % s["state_labels"])
    A("| field | value | source |")
    A("| --- | --- | --- |")
    A("| Active space (%s) | (%s) → `norb %s` | table cell, MOLPRO irrep order |"
      % (s["point_group_labels"], s["active_space"], s["norb"]))
    A("| State-average | (%s) | table cell |" % s["state_average"])
    A("| Multiplicity | %s | state label |" % s["mult"])
    # nel now comes from the docx FOOTNOTE where one exists (sweep_notes S30);
    # spec_index's own ref_nel column predates that extraction and is usually
    # empty, so reporting it unchanged would describe a published number as
    # derived.
    pub = None
    try:
        import submit_spec as _ss
        pub, _why = _ss.published_nel(s)
    except Exception:
        pass
    if pub is not None:
        A("| `nel` | %d | **published** in the docx footnote (logs/spec_refspace.csv) |" % pub)
    elif s["ref_nel"]:
        A("| `nel` | %s | published in the CASSCF footnote |" % s["ref_nel"])
    else:
        A("| `nel` | derived — no footnote | valence count / CLAUDE.md symmetry derivation |")
    A("| Basis | %s | table caption |" % s["table_basis"])
    A("| Geometry / charge | `%s`, verbatim / %s | the file itself |"
      % (s["geometry"], s["charge"]))
    if s["ref_space_text"]:
        A("\n> Footnote: *%s*\n" % s["ref_space_text"])
    A("\nControls copied from the reference, not chemistry decisions — "
      "`grounding_type: questdb_replication`, `grounded_in: []`. "
      "Rule E **suspended** per `questdb/TASK.md`.\n")

    A("## Attempts\n")
    if decs:
        for d in decs:
            A("**Attempt %s** (%s, job %s) — %s"
              % (d["attempt"] or "—", d["timestamp"], d["job_id"], d["diagnosis"]))
            A("  - action: %s" % d["action"])
            A("  - reasoning: %s\n" % d["reasoning"])
    else:
        A("_No decision-log entries recorded for this spec beyond its initial "
          "submission; the readbacks below are the evidence it was judged on._\n")

    if rb:
        A("## Readbacks (attempt %d, from ORCA's own output)\n" % att)
        A("```")
        A(rb)
        A("```\n")

    A("## Result\n")
    if bench:
        A("| method | computed | QUESTDB published | residual | TBE/AVTZ | residual vs TBE |")
        A("| --- | --- | --- | --- | --- | --- |")
        for b in bench:
            A("| %s | %s | %s | %s | %s | %s |"
              % (b["method"], b["computed_eV"], b["questdb_published_eV"],
                 b["residual_vs_questdb"], b["tbe_eV"], b["residual_vs_tbe"]))
        A("\nStates paired to the reference by character and irrep, never by "
          "energy order (CLAUDE.md, \"Scoring a finished sweep\").\n")
    else:
        A("_Not yet scored._\n")

    A("## Known deviations from the reference\n")
    A("- QUESTDB used **MOLPRO** without RI; this template applies "
      "`AutoAux RIJCOSX`.")
    A("- Frozen core: paper §2.6 is FC; ORCA's default FC is used.")
    A("- The published CASPT2/CASPT3 level shift of 0.3 au does not apply to "
      "SC-NEVPT2, the only PT2 in scope.\n")

    path = os.path.join(QDBM, "runs", mol_id, "verdict.md")
    os.makedirs(os.path.dirname(path), exist_ok=True)
    open(path, "w").write("\n".join(L))
    return path


if __name__ == "__main__":
    if "--all-scored" in sys.argv:
        ids = sorted({r["mol_id"] for r in load("benchmark_results.csv")})
    elif "--all-with-attempts" in sys.argv:
        # S145. --all-scored covers only specs that reached the results file,
        # which silently excludes every spec that was SUBMITTED and has not been
        # scored yet -- in-flight jobs, diagnostic `__sNNb` variants, and the
        # long transition-metal runs. Submitting a spec is itself a decision
        # (which space, which guess, which converger), and CLAUDE.md requires
        # the decision and its reasoning to be recorded per molecule, not the
        # outcome once it happens to be good. So the unit is "has an attempt",
        # not "has a score".
        import glob as _glob
        ids = sorted({os.path.basename(os.path.dirname(d))
                      for d in _glob.glob(os.path.join(QDBM, "runs", "*", "attempt_*"))
                      if re.match(r"^attempt_\d+$", os.path.basename(d))})
    else:
        ids = sys.argv[1:]
    for m in ids:
        p = write(m)
        if p:
            print("wrote %s" % os.path.relpath(p, QDBM))
