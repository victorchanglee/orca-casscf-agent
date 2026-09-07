#!/usr/bin/env python3
"""Is the banked root the state the reference names?

`verify_banked.py` asks whether a banked number is one the run produced. That
is transcription, and it passes at 857/857 while saying nothing about IDENTITY:
a run can produce a perfectly good number for the wrong state, and CLAUDE.md is
explicit that pairing dominates the reported error -- "the same runs score
several times worse under naive pairing than under character-aware pairing,
with nothing about the chemistry different".

This is the identity check. It reads what the reference itself states about a
state and asks whether the ROOT that carries the banked value agrees.

Three tests, in order of how decisive they are:

  irrep/mult   The reference's `state_label` names both -- `1B1g(n_pi*)` is the
               first singlet of B1g. Under `! UseSym` ORCA prints MULT and
               IRREP for every root in its transition table. A banked value
               sitting on a root of a different irrep is not the published
               state, whatever its energy. This is the sharpest test available
               and it needs no extra jobs.
  rank         For a reference the paper marks a genuine double
               (`pct_T1_CC3` < 50), the banked root must carry double
               character. A computed single paired to a doubly-excited
               reference is the error CLAUDE.md names explicitly, and it is
               invisible to every energy-based check. Delegated to
               qtools/rank_census.py, which already owns the thresholds.
  proximity    Reported, never enforced: is the banked root the one NEAREST
               the published value? Pairing by proximity is forbidden, so this
               is a check on the PROCESS, not on the state. If every banked
               value were the nearest root, the pairing would be indist-
               inguishable from energy-order pairing; cases where a further
               root was deliberately chosen are the evidence that character
               actually drove the choice.

What it cannot do, stated so the output is not over-read: a linear molecule's
term symbol (Sigma/Pi/Delta) is not an ORCA irrep -- it spans one or two D2h
subgroup blocks -- so those rows are reported `linear_term`, not matched. A
symmetry-free run prints no irrep at all and is reported `symmetry_off`. Both
are honest gaps, not passes.

Usage:  python qtools/verify_pairing.py [--self-test] [--csv OUT.csv]
"""
from __future__ import annotations

import argparse
import collections
import csv
import os
import re
import sys
from pathlib import Path

QDBM = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(QDBM / "qtools"))
import verify_banked as VB          # noqa: E402  the shared scan + its cache

RESULTS = QDBM / "logs" / "benchmark_results.csv"
REFERENCE = QDBM / "logs" / "questdb_sc_nevpt2_reference.csv"

TOL_EV = VB.TOL_EV
GENUINE_DOUBLE_PCT_T1 = 50.0        # the paper's own threshold, via TASK.md

# A leading ordinal may be written `1_2A1(...)` or `22B2(...)`; in both the
# multiplicity is the LAST digit of the leading run and the irrep follows.
# Same rule build_reference_table.label_mult uses, and it matters: "12B2" is
# the FIRST doublet B2, not multiplicity twelve.
LABEL_RE = re.compile(r"^\s*(\d+(?:_\d+)?)\s*([A-Za-z][A-Za-z0-9'\"_+-]*)")

# An ENGLISH ORDINAL prefix, which is not a multiplicity. `2nd_1Pi(ScF)` is the
# SECOND singlet Pi; reading its leading "2" as the multiplicity made scf__s03
# and sch__s03 report a mult mismatch against their own singlet runs.
ORDINAL_RE = re.compile(r"^\s*\d+(st|nd|rd|th)[_\s-]*", re.I)

# Descriptor suffixes the arm appends to a state label. They are bookkeeping,
# not part of the irrep: `2A2_root1`, `1Ag_DOUBLE`, `22E'(...)_B1component`.
# Only stripped when doing so yields an irrep the REFERENCE ITSELF declares
# for that molecule, so the strip can never invent an agreement.
COMPONENT_RE = re.compile(r"_([A-Za-z][A-Za-z0-9'\"]*)component$", re.I)

# Term symbols of linear molecules. These are NOT ORCA irreps -- in the D2h or
# C2v subgroup ORCA actually works in, Pi and Delta each span TWO one-
# dimensional blocks. Matching them against a printed irrep would either fail
# on every linear molecule or need a mapping that silently accepts either
# component, so they are reported as unverifiable by this route instead.
LINEAR_TERMS = ("sigma", "pi", "delta", "phi", "gamma")


# Correlation of a linear molecule's term symbol into the abelian subgroup
# ORCA actually works in, with the molecular axis along z (manual 2.19.4: the
# unique highest-order axis becomes z). A degenerate term spans TWO one-
# dimensional blocks, which is why a set is returned and why finding only one
# component is not a violation.
#
# NOT asserted from memory: this table was DERIVED from the 226 linear rows in
# this sweep -- the irrep each banked root actually sits in, tabulated by term
# -- and every observed pair falls inside it, with no term landing in an irrep
# the table forbids. The self-test carries those observed pairs as known-pass
# cases and the forbidden combinations as known-fail.
LINEAR_CORRELATION = {
    # C-infinity-v -> C2v
    ("sigma", "+", ""):  {"a1"},
    ("sigma", "-", ""):  {"a2"},
    ("pi",    "",  ""):  {"b1", "b2"},
    ("delta", "",  ""):  {"a1", "a2"},
    ("phi",   "",  ""):  {"b1", "b2"},
    # D-infinity-h -> D2h
    ("sigma", "+", "g"): {"ag"},
    ("sigma", "+", "u"): {"b1u"},
    ("sigma", "-", "g"): {"b1g"},
    ("sigma", "-", "u"): {"au"},
    ("pi",    "",  "g"): {"b2g", "b3g"},
    ("pi",    "",  "u"): {"b2u", "b3u"},
    ("delta", "",  "g"): {"ag", "b1g"},
    ("delta", "",  "u"): {"au", "b1u"},
    ("phi",   "",  "g"): {"b2g", "b3g"},
    ("phi",   "",  "u"): {"b2u", "b3u"},
}

_TERM_BASE = (("sigma", "sigma"), ("delta", "delta"), ("phi", "phi"),
              ("pi", "pi"), ("s", "sigma"), ("d", "delta"), ("p", "pi"))


def parse_linear_term(token):
    """`Sigma_u+`, `Sigmau+`, `S+g`, `Pi_g`, `Deltau` -> (base, sign, gu).

    The docx extraction spells these several ways -- the greek letter may
    survive, be transliterated to its initial, or be dropped -- and g/u and the
    sign appear on either side. Returns (None, None, None) if it is not a
    linear term.
    """
    t = re.sub(r"[^A-Za-z+-]", "", (token or "")).lower()
    # descriptor suffixes seen in this sweep: _alt, _2nd, _A2component
    for junk in ("component", "alt", "2nd", "3rd", "1st", "root", "top"):
        t = t.replace(junk, "")
    base = None
    for prefix, name in _TERM_BASE:
        if t.startswith(prefix):
            base, t = name, t[len(prefix):]
            break
    if base is None:
        return None, None, None
    sign = "+" if "+" in t else ("-" if "-" in t else "")
    rest = t.replace("+", "").replace("-", "")
    gu = "g" if rest.startswith("g") else ("u" if rest.startswith("u") else "")
    return base, sign, gu


def parse_label(label):
    """-> (mult, irrep_token) or (mult, None) or (None, None)."""
    lab = (label or "").replace("\u2032", "'").replace("\u2033", '"')
    lab = ORDINAL_RE.sub("", lab)
    m = LABEL_RE.match(lab)
    if not m:
        return None, None
    digits = m.group(1).replace("_", "")
    mult = int(digits[-1]) if digits else None
    return mult, m.group(2)


def resolve_irrep(token, declared):
    """The irrep this label names IN THE GROUP THE RUN USED, or None.

    `declared` is the reference's own `point_group_labels` -- the abelian
    subgroup ORCA works in. The state_label, however, is written in the FULL
    group: benzene's `1A2u` is D6h while the run is D2h, methyl's `A1'` is D3h,
    C2's `Sigma+g` is D-infinity-h. Those are not the same alphabet, and
    comparing across them either fails on every high-symmetry molecule or needs
    a correlation table.

    So the rule is: a comparison is only attempted when the label's irrep is
    one the reference ITSELF declares. Anything else is reported as needing a
    group reduction, which is an honest gap rather than a mismatch. Two
    reductions ARE resolved, both because the label states them outright:
      * a trailing descriptor (`_root1`, `_DOUBLE`) stripped when what remains
        is a declared irrep;
      * an explicit component (`22E'(pi_3pxy)_B1component` -> B1), which is the
        reference naming the subgroup block itself.
    """
    if not token:
        return None
    decl = {norm_irrep(x) for x in (declared or []) if x}
    if not decl:
        return None
    comp = COMPONENT_RE.search(token)
    if comp and norm_irrep(comp.group(1)) in decl:
        return norm_irrep(comp.group(1))
    cand = norm_irrep(token)
    if cand in decl:
        return cand
    # trim descriptor suffixes right to left, accepting only a declared irrep
    parts = token.split("_")
    for i in range(len(parts) - 1, 0, -1):
        trimmed = norm_irrep("_".join(parts[:i]))
        if trimmed in decl:
            return trimmed
    return None


def is_linear_term(tok):
    t = (tok or "").lower()
    return any(t.startswith(x) for x in LINEAR_TERMS)


def norm_irrep(s):
    """ORCA's irrep as printed vs the label's spelling, compared fairly.

    Case and punctuation only -- `A''` and `a\"` are the same irrep written two
    ways, and readback 3's rule applies: normalise punctuation and encoding
    before comparing any structural label from two sources.
    """
    s = (s or "").strip().lower()
    s = s.replace("′", "'").replace("″", "''").replace('"', "''")
    return re.sub(r"[^a-z0-9']", "", s)


def _num(s):
    s = (s or "").strip()
    try:
        return float(s)
    except ValueError:
        return None


def roots_for(mol_id, method, by_spec):
    """[(mult, irrep, root, dE)] over this spec's attempt outputs."""
    tag = {"SA-CASSCF": "casscf", "SC-NEVPT2": "nevpt2"}[method]
    out = []
    for path, t in sorted(by_spec.get(mol_id, {}).items()):
        keyed = (t.get("keyed") or {}).get(tag) or {}
        for (mult, irrep, root), de in keyed.items():
            out.append((mult, irrep, root, de, path))
    return out


def classify(row, ref_row, by_spec):
    """-> (verdict, detail). One banked row against the state it claims."""
    value = _num(row["computed_eV"])
    if value is None:
        return "no_value", ""
    want_mult, want_irrep = parse_label(row["state_label"])
    cands = roots_for(row["mol_id"], row["method"], by_spec)
    if not cands:
        return "no_keyed_table", "single-block run or no transition table"

    hits = [c for c in cands if abs(c[3] - value) <= TOL_EV]
    if not hits:
        return "root_not_located", "value not among this spec's keyed roots"

    got_irreps = {norm_irrep(c[1]) for c in hits if c[1]}
    got_mults = {c[0] for c in hits}
    detail = "root(s) mult=%s irrep=%s" % (
        ",".join(str(m) for m in sorted(got_mults)),
        ",".join(sorted(x for x in got_irreps)) or "-")

    # Multiplicity first: it is group-independent, so it is comparable even
    # where the irrep alphabets are not. The reference's own `mult` column is
    # preferred over the label's leading digit -- the column is a control
    # copied from the published table, the digit is parsed prose.
    ref_mult = None
    if ref_row:
        try:
            ref_mult = int(ref_row["mult"])
        except (TypeError, ValueError, KeyError):
            ref_mult = None
    want_mult = ref_mult if ref_mult is not None else want_mult
    if want_mult is not None and got_mults and want_mult not in got_mults:
        return "mult_mismatch", "reference says mult %d; %s" % (want_mult, detail)
    if not got_irreps:
        return "symmetry_off", detail
    if want_irrep is None:
        return "label_unparsed", detail
    if is_linear_term(want_irrep):
        base, sign, gu = parse_linear_term(want_irrep)
        allowed = LINEAR_CORRELATION.get((base, sign, gu))
        if allowed is None:
            return "linear_term", ("%s: no correlation entry; %s"
                                   % (want_irrep, detail))
        if got_irreps <= allowed:
            return "match_linear", "%s -> {%s}; %s" % (
                want_irrep, ",".join(sorted(allowed)), detail)
        return "irrep_mismatch", "%s correlates to {%s}; %s" % (
            want_irrep, ",".join(sorted(allowed)), detail)

    declared = [x.strip() for x in (ref_row or {}).get(
        "point_group_labels", "").split(",") if x.strip()]
    resolved = resolve_irrep(want_irrep, declared)
    if resolved is None:
        return "group_reduction", ("label %s is not among the reference's own "
                                   "%s; %s" % (want_irrep,
                                               ",".join(declared) or "(none)", detail))
    if resolved in got_irreps:
        return "match", detail
    return "irrep_mismatch", "label says %s (-> %s); %s" % (want_irrep, resolved, detail)


def nearest_report(row, by_spec):
    """Was the banked root the nearest to the published value? (process check)"""
    value, pub = _num(row["computed_eV"]), _num(row["questdb_published_eV"])
    if value is None or pub is None:
        return None
    cands = roots_for(row["mol_id"], row["method"], by_spec)
    des = sorted({round(c[3], 6) for c in cands})
    if not des:
        return None
    nearest = min(des, key=lambda d: abs(d - pub))
    return abs(nearest - value) <= TOL_EV


def run(out_csv=None):
    scanned = VB.load_scan()
    by_spec = collections.defaultdict(dict)
    for p, t in scanned.items():
        by_spec[Path(p).parent.parent.name][p] = t
    if not any((t.get("keyed") or {}).get("nevpt2") for t in scanned.values()):
        print("REFUSING: the scan cache carries no keyed roots. Re-run\n"
              "  python qtools/verify_banked.py --refresh\n"
              "first; an unkeyed cache would report every row unverifiable.")
        return 1

    ref = {(r["mol_id"], r["state_label"]): r
           for r in csv.DictReader(open(REFERENCE))}
    rows = list(csv.DictReader(open(RESULTS)))

    tally = collections.Counter()
    detail = []
    nearest_yes = nearest_no = 0
    for r in rows:
        if _num(r["computed_eV"]) is None:
            continue
        v, d = classify(r, ref.get((r["mol_id"], r["state_label"])), by_spec)
        tally[v] += 1
        if v not in ("match", "match_linear"):
            detail.append((r["mol_id"], r["state_label"], r["method"],
                           r["computed_eV"], v, d))
        if r["method"] == "SC-NEVPT2":
            n = nearest_report(r, by_spec)
            if n is True:
                nearest_yes += 1
            elif n is False:
                nearest_no += 1

    total = sum(tally.values())
    print("=" * 70)
    print("PAIRING CHECK -- is the banked root the state the reference names?")
    print("=" * 70)
    print("  scored rows examined     %5d\n" % total)
    for k in ("match", "match_linear", "irrep_mismatch", "mult_mismatch",
              "root_not_located", "linear_term", "group_reduction",
              "symmetry_off", "label_unparsed", "no_keyed_table"):
        if tally[k]:
            print("  %-18s %5d   %s" % (k, tally[k], {
                "match": "mult AND irrep agree with the label",
                "match_linear": "term symbol correlates to the root's irrep",
                "irrep_mismatch": "*** banked root is a different irrep ***",
                "mult_mismatch": "*** banked root is a different multiplicity ***",
                "root_not_located": "value not among the keyed roots (see below)",
                "linear_term": "term symbol with no correlation entry",
                "symmetry_off": "run printed no irrep; identity rests on character",
                "group_reduction": "label is in the FULL group, run is in the abelian subgroup",
                "label_unparsed": "reference label carries no mult/irrep",
                "no_keyed_table": "single-block run: no transition table to key on",
            }[k]))
    print("\n  PROCESS CHECK (SC-NEVPT2): was the banked root the NEAREST to the")
    print("  published value?  nearest %d / further %d" % (nearest_yes, nearest_no))
    print("  Pairing by proximity is forbidden; a nonzero 'further' count is the")
    print("  evidence that character, not energy order, drove those choices.")

    hard = [d for d in detail if d[4] in ("irrep_mismatch", "mult_mismatch")]
    if hard:
        print("\nIDENTITY MISMATCHES")
        for d in hard:
            print("  %-26s %-26s %-10s %9s  %-15s %s"
                  % (d[0], d[1][:26], d[2], d[3], d[4], d[5]))
    if out_csv:
        with open(out_csv, "w", newline="") as fh:
            w = csv.writer(fh, lineterminator="\n")
            w.writerow(["mol_id", "state_label", "method", "computed_eV",
                        "verdict", "detail"])
            w.writerows(detail)
        print("\nwrote %s" % out_csv)
    return 0


# ----------------------------------------------------------------- self-test
def self_test():
    fails = 0

    def ck(cond, msg):
        nonlocal fails
        if not cond:
            print("FAIL: %s" % msg)
            fails += 1

    # --- label parsing, on real labels from the reference file
    ck(parse_label("1B1g(n_pi*)") == (1, "B1g"), "1B1g")
    ck(parse_label("3A1(pi,pi*)") == (3, "A1"), "3A1")
    ck(parse_label("1A''(n_pi*)") == (1, "A''"), "1A''")
    # KNOWN-WRONG: an ordinal prefix must not be read as the multiplicity.
    # "22B2" is the SECOND doublet of B2, not multiplicity 22.
    ck(parse_label("22B2(p*s*)") == (2, "B2"), "22B2 -> mult 2")
    ck(parse_label("32A1(sigma_3pz)") == (2, "A1"), "32A1 -> third doublet A1")
    ck(parse_label("1_4A1(sigma_pi*)") == (4, "A1"), "1_4A1 -> mult 4")
    # linear terms are recognised and NOT matched against an irrep
    ck(is_linear_term(parse_label("2Sigma+(sigma_sigma*)")[1]), "Sigma+ is linear")
    ck(is_linear_term("Pi_g") and is_linear_term("Deltau"), "Pi_g/Deltau linear")
    ck(not is_linear_term("B1g") and not is_linear_term("A''"), "abelian not linear")

    # --- irrep normalisation: same irrep, two spellings
    ck(norm_irrep("A''") == norm_irrep('A"'), "A'' == A\"")
    ck(norm_irrep(" b1G ") == "b1g", "case/space")
    # KNOWN-WRONG: normalisation must not collapse DIFFERENT irreps
    ck(norm_irrep("B1g") != norm_irrep("B1u"), "B1g != B1u")
    ck(norm_irrep("A'") != norm_irrep("A''"), "A' != A''")

    # --- classification, against a synthetic run whose roots are keyed
    keyed = {"keyed": {"nevpt2": {(1, "B1g", 0): 5.000, (1, "B2u", 0): 7.000},
                       "casscf": {}}}
    by_spec = {"x__s00": {"/runs/x__s00/attempt_01/x.out": keyed}}

    D2H = "ag,b3u,b2u,b1g,b1u,b2g,b3g,au"

    def rw(label, val):
        return {"mol_id": "x__s00", "state_label": label, "method": "SC-NEVPT2",
                "computed_eV": val, "questdb_published_eV": "5.100"}

    def rr(mult="1", pg=D2H):
        return {"mult": mult, "point_group_labels": pg}

    ck(classify(rw("1B1g(n_pi*)", "5.000"), rr(), by_spec)[0] == "match",
       "matching irrep")
    # KNOWN-WRONG: the value is real and the run produced it, but on a root of
    # a DIFFERENT irrep -- exactly the failure transcription cannot see.
    ck(classify(rw("1B1g(n_pi*)", "7.000"), rr(), by_spec)[0] == "irrep_mismatch",
       "irrep mismatch caught")
    # KNOWN-WRONG: right irrep, wrong multiplicity.
    ck(classify(rw("3B1g(n_pi*)", "5.000"), rr("3"), by_spec)[0] == "mult_mismatch",
       "mult mismatch caught")
    ck(classify(rw("1B1g(n_pi*)", "9.999"), rr(), by_spec)[0] == "root_not_located",
       "absent value caught")

    # symmetry-free run: irrep is None, so identity is NOT claimed
    nosym = {"keyed": {"nevpt2": {(1, None, 0): 5.000}, "casscf": {}}}
    ck(classify(rw("1B1g(n_pi*)", "5.000"), rr(),
                {"x__s00": {"/a/x__s00/attempt_01/x.out": nosym}})[0] == "symmetry_off",
       "symmetry-off reported, not passed")

    # --- REAL LABELS from logs/questdb_sc_nevpt2_reference.csv. Every one of
    # these was reported as an identity mismatch by the first version of this
    # checker, and every one was the CHECKER's fault. Self-invented fixtures
    # agree with whatever the parser does and would have hidden all of them.
    #
    # 1. A descriptor suffix is not part of the irrep.
    ck(resolve_irrep("A2_root1", ["a1", "b1", "b2", "a2"]) == "a2", "A2_root1 -> a2")
    ck(resolve_irrep("Ag_DOUBLE", D2H.split(",")) == "ag", "Ag_DOUBLE -> ag")
    # 2. An explicit component is the reference naming the subgroup block.
    ck(resolve_irrep("E'_B1component", ["a1", "b1", "b2", "a2"]) == "b1",
       "E'_B1component -> b1")
    # 3. A label in the FULL group must NOT be compared against the subgroup.
    #    benzene's D6h A2u/E2u, methyl's D3h A1', C2's Sigma+g.
    ck(resolve_irrep("A2u", D2H.split(",")) is None, "D6h A2u unresolved in D2h")
    ck(resolve_irrep("E2u", D2H.split(",")) is None, "D6h E2u unresolved in D2h")
    ck(resolve_irrep("A1p", ["a1", "b1", "b2", "a2"]) is None, "D3h A1' unresolved")
    # 4. KNOWN-WRONG: stripping must never INVENT an agreement. A suffix trim
    #    that lands on an irrep the reference does not declare stays unresolved.
    ck(resolve_irrep("B1u_root1", ["a1", "b1", "b2", "a2"]) is None,
       "B1u_root1 not forced onto a C2v label set")
    # 5. An English ordinal prefix is not a multiplicity: `2nd_1Pi` is the
    #    SECOND SINGLET Pi, and reading its "2" as mult flagged scf__s03 and
    #    sch__s03 against their own correct singlet runs.
    ck(parse_label("2nd_1Pi(ScF)")[0] == 1, "2nd_1Pi -> mult 1")
    ck(parse_label("2nd_3Pi")[0] == 3, "2nd_3Pi -> mult 3")
    # 6. The reference's own mult column outranks the parsed digit.
    lin = {"keyed": {"nevpt2": {(1, "B1", 0): 5.000}, "casscf": {}}}
    v, _d = classify(rw("2nd_1Pi(ScF)", "5.000"), rr("1", "a1,b1,b2,a2"),
                     {"x__s00": {"/a/x__s00/attempt_01/x.out": lin}})
    ck(v == "match_linear", "2nd_1Pi in B1 -> match_linear, not mult_mismatch (%s)" % v)

    # --- LINEAR CORRELATION. Every known-pass below is a pair OBSERVED in this
    # sweep's own 226 linear rows (term symbol vs the irrep the banked root
    # actually sits in); the table was derived from them, not asserted from
    # memory. The known-fails are the combinations that table forbids.
    for tok, want in (("Sigma+", ("sigma", "+", "")), ("Sigma-", ("sigma", "-", "")),
                      ("Sigma_u+", ("sigma", "+", "u")), ("Sigmag+", ("sigma", "+", "g")),
                      ("Sigma-u", ("sigma", "-", "u")), ("S+g", ("sigma", "+", "g")),
                      ("Pi", ("pi", "", "")), ("Pi_g", ("pi", "", "g")),
                      ("Piu", ("pi", "", "u")), ("Deltau", ("delta", "", "u")),
                      ("Delta_g", ("delta", "", "g")), ("Delta", ("delta", "", "")),
                      ("Delta_A2component", ("delta", "", "")),
                      ("Pi_2nd", ("pi", "", "")), ("Sigma+_alt", ("sigma", "+", ""))):
        ck(parse_linear_term(tok) == want,
           "term %s -> %s (got %s)" % (tok, want, parse_linear_term(tok)))

    def lincheck(term, irreps, pg):
        run = {"keyed": {"nevpt2": {(1, ir, i): 5.000 for i, ir in enumerate(irreps)},
                         "casscf": {}}}
        return classify(rw("1%s(x)" % term, "5.000"), rr("1", pg),
                        {"x__s00": {"/a/x__s00/attempt_01/x.out": run}})[0]

    C2V, D2H_ = "a1,b1,b2,a2", D2H
    # KNOWN-PASS: observed pairs
    for term, irreps, pg in (("Sigma+", ["A1"], C2V), ("Sigma-", ["A2"], C2V),
                             ("Pi", ["B1", "B2"], C2V), ("Pi", ["B2"], C2V),
                             ("Delta", ["A1", "A2"], C2V), ("Delta", ["A2"], C2V),
                             ("Sigmag+", ["Ag"], D2H_), ("Sigma_u+", ["B1u"], D2H_),
                             ("Sigma-g", ["B1g"], D2H_), ("Sigma-u", ["Au"], D2H_),
                             ("Pi_g", ["B2g", "B3g"], D2H_), ("Piu", ["B2u", "B3u"], D2H_),
                             ("Deltag", ["B1g"], D2H_), ("Deltau", ["Au"], D2H_),
                             ("Deltau", ["B1u"], D2H_)):
        ck(lincheck(term, irreps, pg) == "match_linear",
           "linear known-pass %s in %s" % (term, irreps))
    # KNOWN-FAIL: a term landing where the correlation forbids. Without these
    # the table could be wrong in the permissive direction and never say so.
    for term, irreps, pg in (("Sigma+", ["A2"], C2V), ("Sigma-", ["A1"], C2V),
                             ("Pi", ["A1"], C2V), ("Pi", ["B1", "A1"], C2V),
                             ("Sigmag+", ["B1u"], D2H_), ("Pi_g", ["B2u", "B3u"], D2H_),
                             ("Deltag", ["Au"], D2H_)):
        ck(lincheck(term, irreps, pg) == "irrep_mismatch",
           "linear known-FAIL %s in %s must be caught" % (term, irreps))

    # --- proximity is REPORTED, never used to pair
    ck(nearest_report(rw("1B1g(n_pi*)", "5.000"), by_spec) is True, "nearest true")
    ck(nearest_report(rw("1B1g(n_pi*)", "7.000"), by_spec) is False, "nearest false")

    print("self-test: %s" % ("all checks pass" if not fails else "%d FAILURES" % fails))
    return fails


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--self-test", action="store_true")
    ap.add_argument("--csv", default=None)
    a = ap.parse_args()
    if a.self_test:
        return 1 if self_test() else 0
    if self_test():
        print("refusing to report: self-test failed")
        return 1
    return run(out_csv=a.csv)


if __name__ == "__main__":
    sys.exit(main())
