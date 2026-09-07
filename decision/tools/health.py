"""Convergence health of every RUNNING job: is it going to produce anything?

Written after this scan caught three doomed jobs in three cycles (NCO__s01,
cyanogen_1__s02, triazine__s01), each of which would otherwise have burned its
remaining walltime and returned nothing.

The single number that matters is NOT the gradient -- it is the race between two
deadlines, which is why they are computed side by side:

  * ceiling_h : hours until the run hits `maxiter`, at its own observed iteration rate
  * wall_h    : hours until SLURM kills it

  ceiling < wall  -> the job ENDS ON ITS OWN with a readable .out. Leave it alone;
                     it arrives through the normal unread path even if it aborts
                     at maxiter with "NOT FULLY CONVERGED".
  ceiling > wall  -> the job is killed mid-optimisation. Whether that matters then
                     depends entirely on the gradient TREND, not its value:
                       descending -> harmless. Every completed iteration carries
                                     forward in the .gbw, so a timeout is a genuine
                                     rule A (raise walltime, resubmit, do not
                                     increment the attempt counter).
                       flat/rising -> the expensive case. The wall is spent and
                                      nothing is learned. This is the one to act on.

So the tool reports a VERDICT column combining the two, and that combination --
not the raw ||g|| ranking -- is what separated triazine__s01 from nine other jobs
with worse gradients that were all correctly left alone.

Deliberately reports rather than decides: the fix for a doomed job comes from that
molecule's own output (converger report, occupations, dE sign), never from this
table. Two jobs with identical rows here took different fixes on the same night.

Usage:
  python tools/health.py
  python tools/health.py --self-test
"""
from __future__ import annotations

import glob
import json
import os
import re
import subprocess
import sys
import time

BASE = "/anvil/projects/x-phy250069/Claude/decision"
GRAD_THRESHOLD = 2.50e-04          # CASSCF's own, printed as "Orbital gradient convergence"
TREND_HALF = 12                    # compare median of last 12 against the 12 before them
TREND_FACTOR = 0.85                # must have fallen at least this much to count as descending
MIN_ITERS_FOR_RATE = 10            # below this, iterations/second is noise -- do not project

# A LIMIT CYCLE reads as "descending" to any two-window median test, because the two
# medians differ according to which PHASE of the oscillation each window happens to
# sample. Found 2026-08-31 on NO__s01: genuine descent stopped at iteration 13
# (3.1e-01 -> 2.2e-02) and iterations 14-40 swung between 1.2e-02 and 6.0e-02 forever,
# while this tool reported "DESCENDING -> progress carries" for ~28 hours of a 16-core
# job. The median ratio was 0.783, comfortably under TREND_FACTOR, and entirely an
# artefact of phase.
#
# The discriminator is SWING vs DESCENT. In a genuinely converging run the spread of a
# window is CAUSED by its descent, so the two are comparable. In a limit cycle the run
# swings widely while going nowhere. So flag when the window's max/min ratio is large
# AND the median-to-median descent across the two windows is not.
REJECT_RUN = 4                     # this many byte-identical gradients = steps being rejected
LIMIT_CYCLE_SWING = 2.5            # recent window max/min above this is a wide swing
LIMIT_CYCLE_DESCENT = 2.0          # ...and prior/recent median below this is no real descent
# ENDGAME SUPPRESSION. Near convergence dE -> 0 by definition, so the energy-descent
# override stops discriminating exactly when a run is closest to converging -- and the
# cycle detector then fires on ordinary endgame wobble. Measured on this arm's own runs:
# pyridine__s01 a03 swung 5.75x with a floor at 5.1x threshold and CONVERGED seven macros
# later; diazete__s01 a03 swung 2.52x with a floor at 11.9x and converged at macro 302;
# NO__s01 a01's genuine cycle sat at 72x and was cancelled after ~28 h of nothing. A cut
# at 20x separates all three with a factor-6 gap.
LIMIT_CYCLE_NEAR_THRESHOLD = 20.0  # recent floor within this multiple of GTol -> endgame, not a cycle


# TRAH writes a completely different iteration log: no `MACRO-ITERATION` header and no
# `||g|| =` line anywhere. Its macro steps look like
#     19       -262.668518362212     3.921864e-04                     1.921 (TRAH MAcro)  Yes
# i.e. iteration, energy, GRADIENT, trust radius. Without this, every TRAH run reported
# zero iterations and no gradients and was classified "pre-CASSCF (SCF/integrals)"
# forever -- so it could never be projected, trended, or flagged. Found on 2026-08-31
# with pyrimidine__s01 sitting at "pre-CASSCF" for 6 h while actually at macro 19 with
# ||g|| = 3.9e-04, i.e. nearly converged. TRAH is on four molecules, so this blind spot
# covered a quarter of the running work.
TRAH_MACRO = re.compile(
    r"^\s*(\d+)\s+-?[\d.]+\s+([\d.]+[eE][+-]?\d+).*?\(TRAH MAcro\)", re.M)

# Same line, capturing the ENERGY column. A trust-region method accepts a step only if
# it LOWERS the energy, so E is monotone non-increasing across accepted macros while
# ||g|| is free to rise as the trust radius grows. Trending a TRAH run on its gradient
# therefore asks the wrong question -- see `energy_descending`.
TRAH_MACRO_E = re.compile(
    r"^\s*(\d+)\s+(-?[\d.]+)\s+[\d.]+[eE][+-]?\d+.*?\(TRAH MAcro\)", re.M)


def trah_energies(txt):
    """-> list of TRAH macro energies, or [] if not a TRAH log."""
    return [float(e) for _it, e in TRAH_MACRO_E.findall(txt)]


# The DEFAULT converger prints its per-macro energy in a different format:
#     E(CAS)=  -859.072827615 Eh DE=    0.000000e+00
# Trending on energy must not be TRAH-only. Found 2026-08-31 on ScF__s01, whose plain
# SuperCI_PT log flagged "!! TIMES OUT FLAT/RISING" while lowering E(CAS) by ~4 mEh on
# EVERY macro (-22.5 mEh over its last six) -- the same false alarm the TRAH fix had
# just closed, reappearing through the branch that fix did not cover.
#
# Note the weaker guarantee: TRAH's energy is monotone because it only ACCEPTS downhill
# steps, whereas a state-averaged SuperCI_PT energy may legitimately rise. That is fine
# here, because `energy_descending` is only ever used to OVERRIDE a flat/rising gradient
# with positive evidence of progress; when the energy is not descending the gradient
# test still governs.
PLAIN_MACRO_E = re.compile(r"E\(CAS\)=\s*(-?[\d.]+)")


def macro_energies(txt):
    """-> per-macro energies from whichever converger wrote this log ([] if neither)."""
    return trah_energies(txt) or [float(e) for e in PLAIN_MACRO_E.findall(txt)]


def energy_descending(energies, k=6, tol=1e-6):
    """True when the last `k` macros lowered the energy by more than `tol` hartree.

    The right progress test for a trust-region run. Found 2026-08-31: after gradient
    de-duplication, NCO__s01 and pyrimidine__s01 both flagged '!! TIMES OUT FLAT/RISING'
    while both were sitting at their LOWEST energy yet and still descending (-1.47e-03
    and -9.29e-05 Eh over their last six macros). Their gradients genuinely were not
    descending; the gradient is simply not what measures progress here.

    `tol` is deliberately small: a run inching down by 1e-5 Eh/macro is making real if
    slow progress, and calling that 'flat' is what produces the false alarm.
    """
    if len(energies) < k + 1:
        return False
    return (energies[-1] - energies[-1 - k]) < -tol


def trah_progress(txt):
    """-> (iteration count, gradient list) from a TRAH log, or (0, []) if not TRAH."""
    hits = TRAH_MACRO.findall(txt)
    if not hits:
        return 0, []
    return len(hits), [float(g) for _it, g in hits]


def _median(xs):
    s = sorted(xs)
    n = len(s)
    return s[n // 2] if n % 2 else 0.5 * (s[n // 2 - 1] + s[n // 2])


def drop_rejected_runs(grads, n=REJECT_RUN):
    """Collapse each run of >= n byte-identical gradients to a single sample.

    A trust-region rejection run reprints the SAME accepted-point gradient once per
    rejected trial step (see `is_rejecting_steps`). Those repeats are not iterations of
    the optimisation -- they are the optimiser standing still -- and leaving them in
    poisons any windowed trend test, because a window can fill with a stuck phase and
    then get compared against a live one.

    Found 2026-08-31 on NCO__s01: seven identical 2.040089e-04 values from macros 14-20
    filled the prior window, so `is_descending` compared that stuck phase against a live
    ~5e-03 phase and returned True. The verdict happened to be right -- the run WAS
    progressing, by 1.47 mEh over its last six macros -- but for the wrong reason, and
    the same arithmetic would just as happily excuse a run that had genuinely stalled.
    A test that can be right by accident is not a test.
    """
    out, i = [], 0
    while i < len(grads):
        j = i
        while j < len(grads) and grads[j] == grads[i]:
            j += 1
        run = j - i
        # A run of n or more identical values is a rejection run: keep ONE sample of it,
        # so the window sees "the optimiser sat here" as a single event rather than as
        # n iterations of evidence. Shorter repeats are kept whole -- two equal
        # gradients in a row is ordinary numerical coincidence, not a stuck optimiser.
        out.extend(grads[i:j] if run < n else [grads[i]])
        i = j
    return out


def is_descending(grads):
    """Median of the most recent half-window vs the half-window before it.

    NOT `grads[-1] < grads[-25]`, which was the first implementation and was wrong in
    a way the self-test caught: with exactly 26 samples that reaches back to iteration
    1, so a run that fell from 1e-1 to 1e-3 and is now RISING through 9e-3 still scored
    as descending -- the head of the trajectory drowning out the tail. Medians also
    make the verdict immune to a single spike, which matters because a one-iteration
    excursion (triazine__s01's 6.5x jump) is a real event that should not be smoothed
    away NOR be allowed to flip the verdict on its own.

    Too few samples returns False deliberately: "not enough evidence to call it
    descending" is the conservative reading, since descending is the verdict that says
    'leave this job alone'.
    """
    if len(grads) < 2 * TREND_HALF:
        return False
    recent, prior = grads[-TREND_HALF:], grads[-2 * TREND_HALF:-TREND_HALF]
    return _median(recent) < _median(prior) * TREND_FACTOR


def is_rejecting_steps(grads, n=REJECT_RUN):
    """True when the last `n` gradients are byte-identical -- TRAH rejecting trial steps.

    A trust-region method that proposes an uphill step REJECTS it and shrinks the trust
    radius, so the accepted point does not move and its gradient is reprinted verbatim.
    The run is stuck, not converged -- but the ||g|| column shows whatever value it is
    stuck AT, which can sit right on the threshold and read as "nearly there".

    Found 2026-08-31 on NCO__s01: macro 14-20 all printed exactly 2.040089e-04 (x thr =
    1) while the energy oscillated between -167.12905 and -167.12250 and the trust
    radius contracted 2.477 -> 0.745. I read it as near-converged across five cycles.
    At macro 21 TRAH escaped to a genuinely lower energy (-167.129153) and the gradient
    rose to 1.11e-02, which is the escape, not a regression.

    Informational, not "!!": the run continues either way, and the honest report is that
    the number on screen is stale rather than that the job is doomed.
    """
    if len(grads) < n:
        return False
    tail = grads[-n:]
    return all(g == tail[0] for g in tail)


def is_limit_cycling(grads):
    """True when the gradient is OSCILLATING rather than converging.

    `is_descending` cannot see this: two medians over adjacent windows of an
    oscillation differ by phase, so a limit cycle scores as descending or rising
    essentially at random. NO__s01 spent ~28 h being reported as "DESCENDING" while
    swinging between 1.2e-02 and 6.0e-02 with no new ground made since iteration 13.

    Swing is measured max/min WITHIN the recent window; descent is measured
    median-to-median ACROSS the two windows. A converging run buys its spread with
    descent, so both are large together. A cycling run has spread without descent.
    """
    if len(grads) < 2 * TREND_HALF:
        return False
    recent, prior = grads[-TREND_HALF:], grads[-2 * TREND_HALF:-TREND_HALF]
    lo = min(recent)
    if lo <= 0:
        return False
    swing = max(recent) / lo
    mr = _median(recent)
    descent = (_median(prior) / mr) if mr > 0 else float("inf")
    return swing > LIMIT_CYCLE_SWING and descent < LIMIT_CYCLE_DESCENT


def sec(t: str) -> int:
    """SLURM elapsed/limit -> seconds. Handles D-HH:MM:SS, HH:MM:SS, MM:SS."""
    d = 0
    if "-" in t:
        ds, t = t.split("-")
        d = int(ds)
    p = [int(x) for x in t.split(":")]
    while len(p) < 3:
        p.insert(0, 0)
    return d * 86400 + p[0] * 3600 + p[1] * 60 + p[2]


def classify(grads, n_iter, maxiter, elapsed_s, limit_s, converged, recent_rate=None,
             energies=None, in_ci=False):
    """-> (last_grad, ceiling_h, wall_h, verdict). Pure, so it can be self-tested.

    `recent_rate` (iterations/second, measured between two runs of this tool) is used in
    preference to the run average whenever it is available. That distinction is not
    cosmetic: on 2026-08-31 `pyridazine__s01` was reported "lands (hits maxiter first)"
    off a 4.5 min/iteration AVERAGE while it had slowed to ~30 min/iteration after
    diverging -- the true projection was ~180 h against 38 h of wall. The optimistic
    verdict said "leave it alone" about a job that had destroyed its own wavefunction.
    A slowing job is exactly the job in trouble, so averaging over its healthy past is
    the wrong summary.
    """
    wall_h = (limit_s - elapsed_s) / 3600.0
    if converged:
        return (grads[-1] if grads else None), None, wall_h, "CONVERGED (post-CASSCF)"
    if not grads:
        # "pre-CASSCF" is wrong once ORCA has reached the CI: the job is inside CASSCF,
        # just before its first macro-iteration completes. The distinction matters
        # because the two suggest different faults -- SCF trouble vs an expensive CI --
        # and the wrong one sends you looking in the wrong place. Found 2026-08-31 on
        # NO__s01, labelled "pre-CASSCF (SCF/integrals)" for 3.5 h while it was actually
        # in CI-ITERATION 9 of a 15,030,015-determinant problem with 8 GB Davidson
        # vectors, saturating all 16 cores (AveCPU 2-06:30 over 3:37 elapsed).
        return (None, None, wall_h,
                "in CASSCF CI, no macro yet" if in_ci else "pre-CASSCF (SCF/integrals)")
    last = grads[-1]
    # Trend tests run on the DE-DUPLICATED series: a trust-region rejection run is the
    # optimiser standing still, and letting those repeats fill a window makes the test
    # compare a stuck phase against a live one (see drop_rejected_runs).
    trend_g = drop_rejected_runs(grads)
    # Two INDEPENDENT descent tests, kept separate because they outrank the limit-cycle
    # detector differently:
    #   e_desc -- the energy fell over the last few macros. A limit cycle CANNOT fake
    #             this, so it beats the cycle detector outright.
    #   g_desc -- the gradient trend fell. A limit cycle CAN fake this (that is the whole
    #             reason is_limit_cycling exists), so it does NOT beat the detector.
    # Collapsing them into one `descending` flag, as this did at first, made the
    # precedence unstatable and produced a false "!! LIMIT CYCLE" on ScF__s01 while its
    # energy was falling 38 mEh per six macros and accelerating.
    e_desc = energy_descending(energies or [])
    g_desc = is_descending(trend_g)
    descending = e_desc or g_desc
    ceiling_h = None
    if maxiter and n_iter and elapsed_s > 0 and n_iter >= MIN_ITERS_FOR_RATE:
        rate = recent_rate if recent_rate is not None else n_iter / elapsed_s
        ceiling_h = ((maxiter - n_iter) / rate) / 3600.0 if rate > 0 else float("inf")
    if n_iter is not None and n_iter < MIN_ITERS_FOR_RATE:
        # A rate from a handful of iterations is noise, and acting on it is worse than
        # not looking: on the first live run this branch flagged a job submitted 13
        # MINUTES earlier, off 2 iterations, as needing a decision -- i.e. it would have
        # had me cancel the fix I had just deployed.
        return last, None, wall_h, f"too early to project ({n_iter} iters)"
    # A falling energy means the run is going somewhere, whatever the gradient does.
    # A run whose recent gradient floor is already within LIMIT_CYCLE_NEAR_THRESHOLD of
    # the CASSCF threshold is in its endgame; swinging there is normal and has twice
    # resolved into convergence in this arm. Suppress the cycle verdict, never the flat/
    # rising one -- a genuinely stuck run far from threshold is unaffected.
    near_thr = bool(trend_g) and min(trend_g) < LIMIT_CYCLE_NEAR_THRESHOLD * GRAD_THRESHOLD
    cycling = is_limit_cycling(trend_g) and not e_desc and not near_thr
    if ceiling_h is not None and ceiling_h <= wall_h:
        # It ends on its own with a readable .out either way, so this is not a "!!" --
        # but say WHY it will fail, so the maxiter abort is not read as a fresh mystery.
        verdict = ("lands (hits maxiter first) -- but LIMIT CYCLING, expect no convergence"
                   if cycling else "lands (hits maxiter first)")
    elif cycling:
        # Checked BEFORE `descending`, which cannot see an oscillation and will happily
        # excuse one as progress. This is the wall-spent-for-nothing case wearing the
        # trend test's blind spot.
        verdict = "!! TIMES OUT in a LIMIT CYCLE -- swinging, no new ground"
    elif descending:
        verdict = "times out, but DESCENDING -> rule A, progress carries"
    elif len(grads) < 2 * TREND_HALF:
        # NOT "!!". `is_descending` returns False when it lacks samples, which is the
        # right conservative default for *that* function but the wrong thing to
        # escalate on: it makes "I cannot tell" indistinguishable from "measured flat".
        # On 2026-08-31 this flagged `cyanogen_1__s02` nine iterations after I had
        # restarted it -- during the transient a converger change necessarily causes --
        # while it was in fact descending cleanly and had already beaten the energy of
        # the plateau it was restarted from. A checker that cries wolf on every fresh
        # job trains you to skim exactly the rows that matter.
        verdict = f"trend unknown ({len(grads)} samples, need {2 * TREND_HALF})"
    else:
        verdict = "!! TIMES OUT FLAT/RISING -- wall spent for nothing"
    return last, ceiling_h, wall_h, verdict


def belongs_here(workdir, base=BASE):
    """Ownership by the job's WORKING DIRECTORY, never by its name.

    `squeue -u $USER` returns jobs from EVERY arm sharing the account. Two separate
    false readings came out of that on 2026-08-31, in opposite directions:

      * `ch2n__s07` / `mcrpa3_ch2n_s07` belong to questdb/runs/ and were reported as
        this arm's "helper/probe job", because the .out glob under decision/runs/ found
        nothing -- the right lookup giving the wrong label.
      * `scs` belongs to energies/runs/ but a name-based filter ADOPTED it, because
        this arm really does have a spec called `ScS`. That collision is genuine and
        no amount of name normalisation resolves it: same name, different arm.

    Both questdb/ and energies/ are directories TASK.md puts explicitly out of bounds,
    so a foreign job wearing one of this arm's labels is precisely the state in which
    someone later "resolves" it by opening its WorkDir. The working directory settles
    ownership exactly, and reading the path STRING from squeue is not reading anything
    inside those directories.
    """
    return bool(workdir) and os.path.normpath(workdir).startswith(os.path.normpath(base) + os.sep)


HISTORY = os.path.join(BASE, "logs", "health_history.json")
MIN_SAMPLE_GAP_S = 300     # below this, (delta_iter / delta_t) is quantisation noise
ZERO_RATE_PATIENCE = 1.5   # believe a zero rate only after 1.5x this job's own iteration time
FRESH_OUTPUT_S   = 600     # .out written within this long -> the job is working, not stalled


def _load_history():
    try:
        with open(HISTORY) as fh:
            return json.load(fh)
    except Exception:
        return {}


def _recent_rate(hist, jid, n_iter, now, elapsed_s=None):
    """Iterations/second since this tool last looked at this job, or None.

    ORCA prints no wall-clock per macro-iteration, so the only way to measure a
    *current* rate is to sample across runs. This loop fires every ~15 min, which is
    ample resolution. Returns None (caller falls back to the run average) when there is
    no prior sample or the gap is too short to divide by.

    ZERO ITERATIONS IS NOT EVIDENCE OF A STALL over a window shorter than one
    iteration. Found 2026-08-31 on benzoquinone__s01: CAS(12,15) singlet is a
    25,050,025-determinant CI over 12 roots and takes ~59 min per macro-iteration, so a
    ~15 min sample legitimately sees zero new ones. The tool reported
    "STALLED, 0 it since last check" and an INFINITE ceiling for six consecutive cycles
    while the job was demonstrably alive -- its Davidson scratch files had been written
    minutes earlier and it was inside CI-ITERATION 17. An infinite ceiling is not
    cosmetic: it forces the job out of the "lands" branch and makes the verdict depend
    entirely on the trend test. This is the exact mirror of the limit-cycle bug fixed
    the same day -- that one under-reported, this one over-reports -- and the shared
    lesson is that a sampling window says nothing about events rarer than itself.
    """
    prev = hist.get(str(jid))
    if not prev:
        return None
    p_iter, p_ts = prev.get("iter"), prev.get("ts")
    if p_iter is None or p_ts is None:
        return None
    dt, di = now - p_ts, n_iter - p_iter
    if dt < MIN_SAMPLE_GAP_S or di < 0:
        return None
    if di == 0 and elapsed_s and n_iter and n_iter > 0:
        # Only believe a zero once we have waited longer than this job's own average
        # iteration takes; below that, "no new iteration" is the expected observation.
        if dt < (elapsed_s / n_iter) * ZERO_RATE_PATIENCE:
            return None
    return di / dt            # a believed 0.0 -> ceiling = inf -> flagged


def triage(name, el, st, workdir):
    """-> a finished row for a job that needs no output parsing, or None to parse it.

    Four combinations of (ownership, state), and each must behave differently:

      | ownership | state    | result                                            |
      | mine      | RUNNING  | None -- parse its output, the normal path          |
      | mine      | PENDING  | a "queued" row: needs no decision, must be VISIBLE |
      | foreign   | RUNNING  | a "NOT THIS ARM" row, so the name is not mistaken  |
      | foreign   | PENDING  | dropped entirely -- not this arm's business        |

    Ownership is tested FIRST, deliberately. The state test used to come first and
    simply `continue`, so a queued job of this arm's appeared NOWHERE -- and "absent"
    reads identically to "never submitted". Found 2026-08-31 when cyanogen_1__s02's
    UseSym attempt vanished from the table while sitting PENDING on priority.

    Split out of scan() so all four combinations are testable; live data only ever
    exercised three of them, and the untested one was the branch most recently changed.
    """
    if not belongs_here(workdir):
        if st == "RUNNING":
            return (name, el, None, None, None, None,
                    "NOT THIS ARM -- another arm's job, ignored")
        return (None,)                      # foreign and not running: drop
    if st != "RUNNING":
        return (name, el, None, None, None, None, f"queued ({st}) -- not started yet")
    return None                             # mine and running: parse it


def scan():
    # %Z is the job's working directory -- the field that decides ownership.
    out = subprocess.run(
        ["squeue", "-u", os.environ["USER"], "-h", "-o", "%i|%j|%M|%l|%T|%Z"],
        capture_output=True, text=True).stdout
    hist, now, new_hist = _load_history(), time.time(), {}
    rows = []
    for line in out.strip().splitlines():
        if not line.strip():
            continue
        jid, name, el, lim, st, workdir = line.split("|", 5)
        tri = triage(name, el, st, workdir)
        if tri is not None:
            if tri[0] is not None:
                rows.append(tri)
            continue
        cands = glob.glob(f"{BASE}/runs/{name}/attempt_*/{name}.out")
        if not cands:
            rows.append((name, el, None, None, None, None, "helper/probe job"))
            continue
        f = max(cands, key=os.path.getmtime)
        txt = open(f, errors="replace").read()
        grads = [float(g) for g in re.findall(r"\|\|g\|\| =\s+(\S+)", txt)]
        n = txt.count("MACRO-ITERATION")
        if not grads and n == 0:          # TRAH logs neither -- read its own format
            n, grads = trah_progress(txt)
        energies = macro_energies(txt)    # both convergers print one, in different formats
        conv = bool(re.search(r"HAS CONVERGED|CASSCF CONVERGED AFTER|CALCULATION HAS CONVERGED", txt))
        inp = f[:-4] + ".inp"
        m = re.search(r"maxiter\s+(\d+)", open(inp, errors="replace").read()) if os.path.exists(inp) else None
        try:
            e_s, l_s = sec(el), sec(lim)
        except Exception:
            continue
        rr = _recent_rate(hist, jid, n, now, elapsed_s=e_s)
        # A rate of 0 means "no NEW macro-iteration since last check", which is not the
        # same as stalled: one TRAH macro step spans up to 24 micro-iterations and can
        # run for many minutes. On 2026-08-31 oxalyl_fluoride__s01 was labelled
        # "STALLED" while its .out had been written 9 seconds earlier and its micro
        # iterations were at 1.09e-05, i.e. finishing. The file's mtime settles it for
        # any converger, so a freshly-written log suppresses the stall claim.
        fresh = (now - os.path.getmtime(f)) < FRESH_OUTPUT_S
        if rr == 0.0 and fresh:
            rr = None                      # fall back to the run average; do not claim a stall
        new_hist[str(jid)] = {"iter": n, "ts": now, "name": name}
        last, ch, wh, verdict = classify(grads, n, int(m.group(1)) if m else None,
                                         e_s, l_s, conv, recent_rate=rr,
                                         energies=energies,
                                         in_ci="CI-ITERATION" in txt)
        if rr is not None and ch is not None:
            verdict += f"  [rate: recent {1/rr/60:.0f} min/it]" if rr > 0 else "  [rate: STALLED, 0 it since last check]"
        if is_rejecting_steps(grads):
            verdict += "  [TRAH rejecting steps -- ||g|| is stale, not converged]"
        rows.append((name, el, n, last, ch, wh, verdict))
    try:
        os.makedirs(os.path.dirname(HISTORY), exist_ok=True)
        with open(HISTORY, "w") as fh:
            json.dump(new_hist, fh, indent=1)
    except Exception:
        pass       # a history write failure must never break the scan itself
    rows.sort(key=lambda r: (0 if r[6].startswith("!!") else 1, r[0]))
    return rows


def open_specs(base=BASE):
    """[(spec, job_id)] for every spec whose state.json still claims to be running."""
    import glob as _g
    out = []
    for sj in sorted(_g.glob(f"{base}/runs/*/state.json")):
        try:
            d = json.load(open(sj))
        except Exception:
            continue
        if d.get("status") == "running" and d.get("current_job_id"):
            out.append((os.path.basename(os.path.dirname(sj)), str(d["current_job_id"])))
    return out


def reconcile(specs, queue_ids):
    """Specs claiming to run whose job is NOT in the queue -- pure, so it is self-tested.

    This is the guard for two different failures that look identical in the table:
    a job that died without writing JOB_FINISHED (it simply stops having a row), and a
    truncated view of the output (`tail -N` drops rows off the TOP as the table grows
    when other arms submit). Printing it AFTER the table is deliberate: what survives
    `tail` is the bottom.
    """
    q = {str(j) for j in queue_ids}
    return [(sp, j) for sp, j in specs if j not in q]


def queue_ids():
    try:
        out = subprocess.run(["squeue", "-u", os.environ.get("USER", ""), "-h", "-o", "%i"],
                             capture_output=True, text=True, timeout=60).stdout
        return [l.strip() for l in out.splitlines() if l.strip()]
    except Exception:
        return None          # unknown != empty; never report orphans on a failed squeue


def main():
    rows = scan()
    print(f"{'job':26}{'elapsed':>11}{'it':>6}{'||g||':>10}{'x thr':>8}{'ceil_h':>8}{'wall_h':>8}  verdict")
    for name, el, n, last, ch, wh, verdict in rows:
        print(f"{name:26}{el:>11}{(n if n else '-'):>6}"
              f"{(f'{last:.2e}' if last else '-'):>10}"
              f"{(f'{last/GRAD_THRESHOLD:.0f}' if last else '-'):>8}"
              f"{(f'{ch:.0f}' if ch is not None else '-'):>8}"
              f"{(f'{wh:.0f}' if wh is not None else '-'):>8}  {verdict}")
    n_bad = sum(1 for r in rows if r[6].startswith("!!"))
    mine = [r for r in rows if "NOT THIS ARM" not in r[6]]
    print(f"\nthis arm: {len(mine)} job(s) in the table; other arms: {len(rows) - len(mine)}")
    qi = queue_ids()
    if qi is None:
        print("  (squeue unavailable -- reconciliation skipped, NOT 'nothing missing')")
    else:
        orphans = reconcile(open_specs(), qi)
        if orphans:
            for sp, j in orphans:
                print(f"  !! {sp}: state.json says running (job {j}) but it is NOT in the queue "
                      f"-- check for JOB_FINISHED, else sacct")
        else:
            print("  all specs claiming to run are present in the queue")
    print(f"\njobs needing a decision: {n_bad}")
    return 0


def _self_test():
    HOUR = 3600
    falling = [1e-2 * (0.9 ** i) for i in range(30)]     # genuinely descending tail
    flat = [5e-3] * 30
    cases = [
        # (name, grads, n_iter, maxiter, elapsed, limit, converged, expect_substring)
        ("known-LANDS: ceiling before wall, even though flat",
         flat, 400, 500, 10 * HOUR, 24 * HOUR, False, "lands"),
        ("known-RULE-A: times out but descending",
         falling, 40, 500, 30 * HOUR, 45 * HOUR, False, "rule A"),
        ("known-ACT: times out while flat",
         flat, 200, 500, 6 * HOUR, 12 * HOUR, False, "!!"),
        ("known-CONVERGED: reported regardless of gradient",
         [9e-4], 20, 500, 5 * HOUR, 16 * HOUR, True, "CONVERGED"),
        ("known-PRE-CASSCF: no gradients yet",
         [], 0, 500, 1 * HOUR, 24 * HOUR, False, "pre-CASSCF"),
        ("known-TOO-EARLY: 2 iterations must not be projected from",
         [6e-3, 6e-3], 2, 500, 13 * 60, 48 * HOUR, False, "too early"),
        # NO__s01's REAL series, 2026-08-31: descent stopped at iteration 13, then a
        # limit cycle. `is_descending` scored this 0.783 -- "descending" -- and the tool
        # excused ~28 h of a 16-core job. This is the known-FAIL case the swing/descent
        # test exists for, and it is real data rather than a constructed fixture.
        ("known-ACT: real NO__s01 limit cycle must not read as descending",
         [3.1e-01, 1.8e-01, 8.0e-02, 4.9e-02, 3.9e-02, 3.6e-02, 3.4e-02, 3.2e-02,
          3.1e-02, 2.9e-02, 2.8e-02, 2.5e-02, 2.2e-02, 5.7e-02, 5.8e-02, 6.0e-02,
          6.0e-02, 5.6e-02, 5.9e-02, 5.6e-02, 5.1e-02, 5.0e-02, 5.1e-02, 3.5e-02,
          2.1e-02, 1.8e-02, 1.9e-02, 5.5e-02, 3.4e-02, 4.0e-02, 3.8e-02, 4.0e-02,
          4.1e-02, 4.2e-02, 1.5e-02, 1.2e-02, 1.4e-02, 4.5e-02, 4.4e-02, 4.6e-02],
         41, 500, 43 * HOUR, 48 * HOUR, False, "LIMIT CYCLE"),
        # The known-PASS counterpart: a steep monotone descent has a HUGE window swing
        # (max/min over 12 samples of a 0.7-decay is ~7) and must NOT be flagged, because
        # its spread is bought with real descent. Without this case the swing threshold
        # alone would condemn exactly the healthiest runs.
        ("known-PASS: steep monotone descent is not a limit cycle",
         [1e-1 * (0.7 ** i) for i in range(30)], 40, 500, 30 * HOUR, 45 * HOUR, False,
         "rule A"),
    ]
    ok = True
    for name, g, n, mx, el, lim, conv, want in cases:
        _l, _c, _w, v = classify(g, n, mx, el, lim, conv)
        good = want in v
        ok &= good
        print(f"  {'ok  ' if good else 'FAIL'} {name}  -> {v}")
    # a rising tail must NOT read as descending just because the run STARTED high
    rising_off_a_low = [1e-1] * 5 + [1e-3] * 20 + [9e-3]
    _l, _c, _w, v = classify(rising_off_a_low, 200, 500, 6 * HOUR, 8 * HOUR, False)
    good = v.startswith("!!")
    ok &= good
    print(f"  {'ok  ' if good else 'FAIL'} known-ACT: trend read from the recent window, "
          f"not against iteration 1  -> {v}")
    # a lone spike must not flip a descending run into a false alarm
    _l, _c, _w, v = classify(falling + [5.0], 40, 500, 30 * HOUR, 45 * HOUR, False)
    good = "rule A" in v
    ok &= good
    print(f"  {'ok  ' if good else 'FAIL'} known-RULE-A: one spike does not overturn a "
          f"descending median  -> {v}")
    # sec() parsing, the input every deadline depends on
    good = sec("1-05:03:17") == 104597 and sec("6:20:50") == 22850 and sec("40:11") == 2411
    ok &= good
    print(f"  {'ok  ' if good else 'FAIL'} known-PASS: D-HH:MM:SS / HH:MM:SS / MM:SS all parse")

    # --- arm ownership, on the REAL working directories seen on 2026-08-31 ---
    B = "/anvil/projects/x-phy250069/Claude/decision"
    checks2 = [
        ("known-MINE: a spec attempt dir under decision/",
         belongs_here(f"{B}/runs/ZnO__s01/attempt_03", B) is True),
        ("known-MINE: a probe dir under decision/",
         belongs_here(f"{B}/mcrpa/ScO", B) is True),
        ("known-FOREIGN: questdb/runs/ch2n__s07 (out of bounds)",
         belongs_here("/anvil/projects/x-phy250069/Claude/questdb/runs/ch2n__s07/attempt_08", B) is False),
        ("known-FOREIGN: energies/runs/scs -- the NAME collides with this arm's ScS",
         belongs_here("/anvil/projects/x-phy250069/Claude/energies/runs/scs/attempt_05", B) is False),
        ("known-FOREIGN: a sibling path that merely SHARES the prefix string",
         belongs_here("/anvil/projects/x-phy250069/Claude/decision_other/runs/x", B) is False),
        ("known-FOREIGN: empty workdir is not ownership",
         belongs_here("", B) is False),
    ]
    for n, c in checks2:
        ok &= c
        print(f"  {'ok  ' if c else 'FAIL'} {n}")

    # --- TRAH log parsing: verbatim lines from pyrimidine__s01 / cyanogen_1__s02 ---
    trah_txt = (
        "  ITER       ENERGY            GRADIENT\n"
        "      18       -262.668012345678     5.102030e-04                     1.500 (TRAH MAcro)  No\n"
        "      15     dE    -6.492614e-05     2.238126e-03    -3.2444e-05      0.049 (TRAH MIcro)\n"
        "      19       -262.668518362212     3.921864e-04                     1.921 (TRAH MAcro)  Yes\n")
    n_t, g_t = trah_progress(trah_txt)
    plain = "MACRO-ITERATION 5:\n   ||g|| =     1.234e-03 Max(G)= 1.0e-04 Rot=1,2\n"
    n_p, g_p = trah_progress(plain)
    checks6 = [
        ("known-TRAH: macro lines counted, MIcro lines ignored", n_t == 2),
        # compare with a tolerance, not `==`: writing the expectation as an arithmetic
        # expression (3.921864e-03 / 10) failed on exact float equality even though the
        # parser was correct -- a bug in the test, which is exactly what a self-test is
        # for catching before the tool is trusted.
        ("known-TRAH: gradients read from the correct column",
         len(g_t) == 2
         and abs(g_t[0] - 5.102030e-04) < 1e-12
         and abs(g_t[1] - 3.921864e-04) < 1e-12),
        ("known-NOT-TRAH: a plain SuperCI log yields nothing here", (n_p, g_p) == (0, [])),
        ("known-TRAH: a run at macro 19 is NOT 'pre-CASSCF'",
         not classify(g_t, n_t, 500, 6 * 3600, 24 * 3600, False)[3].startswith("pre-CASSCF")),
    ]
    for n, c in checks6:
        ok &= c
        print(f"  {'ok  ' if c else 'FAIL'} {n}")

    # --- recent-rate vs average: the pyridazine__s01 misread, reproduced exactly ---
    # 138 iterations in 10.3 h (avg 4.5 min/it) but only 1 iteration in the last 30 min.
    avg_only = classify([3.5] * 30, 138, 500, int(10.3 * HOUR), 48 * HOUR, False)
    slowed = classify([3.5] * 30, 138, 500, int(10.3 * HOUR), 48 * HOUR, False,
                      recent_rate=1 / (30 * 60))
    checks3 = [
        ("known-WRONG: the run AVERAGE says this doomed job 'lands'", "lands" in avg_only[3]),
        ("known-RIGHT: the recent rate flags the same job", slowed[3].startswith("!!")),
        ("known-STALLED: zero progress -> infinite ceiling -> flagged",
         classify([3.5] * 30, 138, 500, int(10.3 * HOUR), 48 * HOUR, False,
                  recent_rate=0.0)[3].startswith("!!")),
    ]
    for n, c in checks3:
        ok &= c
        print(f"  {'ok  ' if c else 'FAIL'} {n}")

    # --- too few samples must not escalate: the cyanogen_1__s02 false alarm ---
    # 9 iterations after a converger restart, ceiling beyond the wall, genuinely
    # descending but with nowhere near enough history for is_descending to say so.
    few = classify([6.4e-3, 2.4e-3, 2.5e-2, 3.5e-2, 2.8e-2, 2.3e-2, 1.9e-2, 1.4e-2, 1.3e-2],
                   10, 500, int(1.6 * HOUR), 48 * HOUR, False, recent_rate=1 / (7 * 60))
    checks5 = [
        ("known-QUIET: too few samples reports 'trend unknown', never '!!'",
         few[3].startswith("trend unknown") and not few[3].startswith("!!")),
        ("known-ACT: with enough samples a real flat run still escalates",
         classify(flat, 200, 500, 6 * HOUR, 12 * HOUR, False)[3].startswith("!!")),
        ("known-RULE-A: enough samples and descending is still quiet",
         "rule A" in classify(falling, 40, 500, 30 * HOUR, 45 * HOUR, False)[3]),
    ]
    for n, c in checks5:
        ok &= c
        print(f"  {'ok  ' if c else 'FAIL'} {n}")
    h = {"111": {"iter": 100, "ts": 1000.0}}
    checks4 = [
        ("known-PASS: recent rate measured across samples",
         abs(_recent_rate(h, 111, 110, 2000.0) - 10 / 1000.0) < 1e-12),
        ("known-SKIP: sample gap too short to divide by", _recent_rate(h, 111, 101, 1100.0) is None),
        ("known-SKIP: no prior sample for a new job", _recent_rate(h, 999, 50, 2000.0) is None),
        ("known-PASS: zero progress is a REAL rate of 0, not 'no data'",
         _recent_rate(h, 111, 100, 2000.0) == 0.0),
        # benzoquinone__s01, real numbers: ~59 min/iteration (25,050,025 determinants x
        # 12 roots), sampled 1000 s apart. Zero new iterations is the EXPECTED
        # observation over a window that short and must not read as a stall.
        ("known-PASS: a slow job seeing 0 iters in << 1 iteration is NOT stalled",
         _recent_rate(h, 111, 100, 2000.0, elapsed_s=100 * 3540) is None),
        # The counterpart that keeps the guard honest: a job that normally does one
        # iteration a minute, seen doing none for 1000 s, IS stalled and must still flag.
        ("known-FAIL: a fast job seeing 0 iters for many iterations IS stalled",
         _recent_rate(h, 111, 100, 2000.0, elapsed_s=100 * 60) == 0.0),
        # NCO__s01's real macro 14-20: the SAME value seven times while TRAH rejected
        # uphill steps and contracted its trust radius. Read as near-converged for five
        # cycles because 2.040089e-04 sits right on the threshold.
        ("known-FAIL: seven identical gradients = steps rejected, not converged",
         is_rejecting_steps([1.6e-4, 2.126928e-4] + [2.040089e-04] * 7)),
        # The counterpart: a run genuinely sitting near the threshold still MOVES in the
        # last digits. Identical-to-the-bit is the signature, not merely "similar".
        ("known-PASS: near-threshold but still moving is not rejection",
         not is_rejecting_steps([2.041e-04, 2.040e-04, 2.039e-04, 2.038e-04, 2.037e-04])),
        ("known-PASS: too few samples never claims rejection",
         not is_rejecting_steps([2.04e-04, 2.04e-04])),
        # NCO__s01's real series. Seven identical 2.040089e-04 values (macros 14-20)
        # filled the PRIOR window, so is_descending compared a stuck phase against a
        # live one and returned True -- the right verdict by the wrong arithmetic.
        # De-duplicated, the same series must NOT read as descending on gradients alone.
        ("known-FAIL: a rejection run must not manufacture a 'descending' verdict",
         not is_descending(drop_rejected_runs(
             [1.2e-1,1.8e-2,2.8e-2,3.2e-2,3.3e-2,2.8e-2,3.5e-2,2.7e-2,6.8e-3,6.8e-4,
              1.6e-4,2.1e-4] + [2.040089e-04]*7 +
             [1.1e-2,3.1e-2,5.6e-3,8.4e-3,4.7e-3,4.9e-3]))),
        # ...and de-duplication must leave a clean series untouched.
        ("known-PASS: de-duplication does not alter a series with no rejection run",
         drop_rejected_runs([1e-2,9e-3,8e-3,7e-3,6e-3]) == [1e-2,9e-3,8e-3,7e-3,6e-3]),
        ("known-PASS: a rejection run collapses to a single sample",
         drop_rejected_runs([5e-3] + [2.0e-4]*7 + [1e-3]) == [5e-3, 2.0e-4, 1e-3]),
        # NCO__s01's real TRAH energies, last seven macros: gradients rising, energy
        # falling 1.47 mEh. A trust-region run is progressing iff its ENERGY descends.
        ("known-PASS: rising gradients with falling energy is PROGRESS, not flat",
         energy_descending([-167.129058, -167.129059, -167.129153, -167.129265,
                            -167.130216, -167.130362, -167.130533])),
        # The counterpart: an energy genuinely parked must NOT read as descending, or
        # the override would excuse every stalled TRAH run.
        ("known-FAIL: a parked energy is not descending",
         not energy_descending([-167.130533] * 7)),
        ("known-FAIL: energy drifting UP is not descending",
         not energy_descending([-167.1306, -167.1305, -167.1304, -167.1303,
                                -167.1302, -167.1301, -167.1300])),
        ("known-PASS: too few energy samples never claims descent",
         not energy_descending([-167.13, -167.14])),
        # ScF__s01's real DEFAULT-converger log line. Energy trending must not be
        # TRAH-only: this run flagged FLAT/RISING while dropping ~4 mEh per macro.
        ("known-PASS: the default converger's E(CAS)= line is parsed too",
         macro_energies("   E(CAS)=  -859.072827615 Eh DE=    0.000000e+00\n"
                        "   E(CAS)=  -859.081945760 Eh DE=   -9.118145e-03\n")
         == [-859.072827615, -859.081945760]),
        # ...and a TRAH log must still take the TRAH format in preference.
        ("known-PASS: a TRAH log still parses via the TRAH format",
         macro_energies("   19  -262.668518362212  3.921864e-04   1.921 (TRAH MAcro)  Yes\n")
         == [-262.668518362212]),
        ("known-PASS: a log with neither format yields no energies",
         macro_energies("nothing to see here") == []),
        # All FOUR (ownership, state) combinations. Live data only ever exercised three:
        # there was no foreign PENDING job the day this branch was written, which is
        # exactly the branch that had just changed.
        ("known-PARSE: mine + RUNNING is handed on for output parsing",
         triage("x", "1:00", "RUNNING", BASE + "/runs/x/attempt_01") is None),
        ("known-VISIBLE: mine + PENDING is reported, never silently dropped",
         "queued (PENDING)" in triage("x", "0:00", "PENDING", BASE + "/runs/x")[6]),
        ("known-IGNORED: foreign + RUNNING is labelled, not parsed",
         "NOT THIS ARM" in triage("y", "1:00", "RUNNING", "/somewhere/questdb/runs/y")[6]),
        ("known-DROPPED: foreign + PENDING is dropped entirely",
         triage("y", "0:00", "PENDING", "/somewhere/questdb/runs/y")[0] is None),
        # NO__s01: no macro-iteration yet, but demonstrably inside the CI.
        ("known-CI: no gradients but CI-ITERATION present is NOT 'pre-CASSCF'",
         classify([], 0, 500, 3 * HOUR, 48 * HOUR, False, in_ci=True)[3]
         == "in CASSCF CI, no macro yet"),
        ("known-PRE: no gradients and no CI is still pre-CASSCF",
         classify([], 0, 500, 3 * HOUR, 48 * HOUR, False, in_ci=False)[3]
         == "pre-CASSCF (SCF/integrals)"),
        # PRECEDENCE, on the two REAL trajectories that separate the cases.
        # ScF__s01 a03: gradient swinging 4.9e-02 <-> 1.4e-01, energy falling 38 mEh
        # per six macros. Progress -- the cycle detector must NOT win.
        ("known-PASS: falling energy outranks a swinging gradient",
         "DESCENDING" in classify(
             [5.4e-2, 5.3e-2, 5.1e-2, 5.0e-2, 4.9e-2, 4.9e-2, 7.1e-2, 6.9e-2, 7.2e-2,
              7.3e-2, 7.3e-2, 6.3e-2, 5.9e-2, 1.4e-1] * 2, 53, 500,
             3 * HOUR, 24 * HOUR, False,
             energies=[-859.27640, -859.27999, -859.28407, -859.28848, -859.29292,
                       -859.30058, -859.31483, -859.31834])[3]),
        # NO__s01 a01: the genuine limit cycle -- energy went UP 3.1e-04 Eh over its
        # last six macros. Must still flag.
        ("known-FAIL: a real limit cycle with rising energy still flags",
         classify(
             [3.1e-1, 1.8e-1, 8.0e-2, 4.9e-2, 3.9e-2, 3.6e-2, 3.4e-2, 3.2e-2, 3.1e-2,
              2.9e-2, 2.8e-2, 2.5e-2, 2.2e-2, 5.7e-2, 5.8e-2, 6.0e-2, 6.0e-2, 5.6e-2,
              5.9e-2, 5.6e-2, 5.1e-2, 5.0e-2, 5.1e-2, 3.5e-2, 2.1e-2, 1.8e-2, 1.9e-2,
              5.5e-2, 3.4e-2, 4.0e-2, 3.8e-2, 4.0e-2, 4.1e-2, 4.2e-2, 1.5e-2, 1.2e-2,
              1.4e-2, 4.5e-2, 4.4e-2, 4.6e-2], 41, 500, 43 * HOUR, 48 * HOUR, False,
             energies=[-129.17266, -129.17256, -129.17244, -129.17248, -129.17241,
                       -129.17242, -129.17251, -129.17232, -129.17223, -129.17217]
         )[3].startswith("!!")),
    ]
    for n, c in checks4:
        ok &= c
        print(f"  {'ok  ' if c else 'FAIL'} {n}")
    checks7 = [
        ("known-PASS: a spec whose job is in the queue is not an orphan",
         reconcile([("NO__s01", "20253415")], ["20253415", "999"]) == []),
        ("known-FAIL: a spec whose job left the queue IS reported",
         reconcile([("NO__s01", "20253415")], ["999"]) == [("NO__s01", "20253415")]),
        ("known-PASS: job ids compare as strings, int vs str must still match",
         reconcile([("x", "123")], [123]) == []),
        ("known-PASS: no open specs means nothing to reconcile",
         reconcile([], ["1", "2"]) == []),
    ]
    for n, c in checks7:
        ok &= c
        print(f"  {'ok  ' if c else 'FAIL'} {n}")
    # --- endgame suppression, on the three REAL series that motivated it ---
    # All three are long enough (>= 24 samples) that classify actually reaches the trend
    # test; a shorter slice returns "trend unknown" and would pass a "not a cycle"
    # assertion for the wrong reason, which is how the first version of this test was wrong.
    HR = 3600
    pyr = [0.00827174,0.00945098,0.00493911,0.0033339,0.0014809,0.00135832,0.00102769,
           0.00127213,0.00131565,0.00148861,0.00225514,0.00262523,0.00729785,0.00619424,
           0.00492225,0.00261057,0.00246335,0.00314574,0.00292223,0.00349738,0.00322252,
           0.00253541,0.00274682,0.00350842,0.00283742,0.00100493,0.000817506,0.00115504,
           0.00075311,0.000753422]                       # converged on the energy criterion
    dia = [0.00189485,0.00286428,0.0019823,0.00201252,0.00178387,0.00141869,0.00150426,
           0.00124889,0.00125552,0.000903771,0.000915751,0.000695573,0.000688808,
           0.000691936,0.000698995,0.000670212,0.000679551,0.000850463,0.000567908,
           0.000595259,0.000798525,0.000497335,0.00126125,0.000441389,0.000447492,
           0.000255335,0.000334757,0.000310045,9.76392e-05,9.84346e-05]   # converged
    no1 = [3.1e-01,1.8e-01,8.0e-02,4.9e-02,3.9e-02,3.6e-02,3.4e-02,3.2e-02,3.1e-02,2.9e-02,
           2.8e-02,2.5e-02,2.2e-02,5.7e-02,5.8e-02,6.0e-02,6.0e-02,5.6e-02,5.9e-02,5.6e-02,
           5.1e-02,5.0e-02,5.1e-02,3.5e-02,2.1e-02,1.8e-02,1.9e-02,5.5e-02,3.4e-02,4.0e-02,
           3.8e-02,4.0e-02,4.1e-02,4.2e-02,1.5e-02,1.2e-02,1.4e-02,4.5e-02,4.4e-02,4.6e-02]
    checks8 = [
        ("known-FALSE-ALARM: pyridine a03 (floor 3.0x thr) must NOT read as a cycle",
         "LIMIT CYCL" not in classify(pyr, 60, 500, 2 * HR, 48 * HR, False)[3]),
        ("known-FALSE-ALARM: diazete a03 (floor 0.4x thr) must NOT read as a cycle",
         "LIMIT CYCL" not in classify(dia, 280, 500, 9 * HR, 48 * HR, False)[3]),
        ("known-TRUE: NO__s01 a01 (floor 48x thr) must STILL read as a cycle",
         "LIMIT CYCL" in classify(no1, 41, 500, 43 * HR, 48 * HR, False)[3]),
        ("known-GUARD: each series is long enough to reach the trend test",
         all("trend unknown" not in classify(g, 60, 500, 2 * HR, 48 * HR, False)[3]
             for g in (pyr, dia, no1))),
        ("known-PASS: suppression does not rescue a genuinely FLAT run far from threshold",
         classify([5e-3] * 30, 200, 500, 6 * HR, 12 * HR, False)[3].startswith("!!")),
    ]
    for n, c in checks8:
        ok &= c
        print(f"  {'ok  ' if c else 'FAIL'} {n}")
    print("SELF-TEST", "PASSED" if ok else "FAILED")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(_self_test() if sys.argv[1:2] == ["--self-test"] else main())
