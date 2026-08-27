"""Reference values for a computed state: QUESTDB's own published number
(the recipe answer key, `cas/docx`) and the TBE (the accuracy answer key,
`quest_json`).

One module, reused by every checkpoint, per CLAUDE.md: "reuse and extend
one scoring module across checkpoints rather than rewriting it -- the
rewrite is where the bug gets reintroduced."

Pairing is by CHARACTER, never by energy order (CLAUDE.md "Scoring a
finished sweep"). The two reference sources make that unusually easy here:
the docx names a state's donor/acceptor in its own label -- `1A''(n,π*)` --
and quest_json carries the same thing as a `Type` code (`npi`) plus a
valence/Rydberg flag (`V/R`), so the class is read off both sides rather
than inferred.
"""
import glob
import json
import os
import re

QDBM = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
QUEST_DIR = os.path.join(QDBM, "questdb", "quest_json")

# cas/docx stem -> quest_json basename, for the five that do not match by
# name.  These are the SAME five resolved by chemical identity for the
# geometry in build_spec_index.GEOM_OVERRIDE, and the fact that the same
# mapping is needed independently here is corroboration, not a new guess.
QUEST_NAME_OVERRIDE = {
    "c2": "Carbon_dimer",
    "c2h": "Ethynyl",
    "c3": "Carbon_trimer",
    "criegee": "Criegee_Intermediate",
    "streptocyanine": "Streptocyanine-C1",
}

# quest_json `Type` -> (donor, acceptor), for turning a docx character
# string into the same vocabulary.  `dou` is a genuine double excitation;
# `n.d.` is quest_json's own "not determined" and never matches anything.
GREEK = {"π": "p", "σ": "s", "Π": "p", "Σ": "s", "δ": "d"}


def _ascii(s):
    return "".join(GREEK.get(c, c) for c in s)


def char_class(character):
    """docx character label -> quest_json `Type` code, or '' if unclear.

    The tables write a state's character two ways and both have to be read:

      `n,π*`          donor , acceptor            -> npi
      `n-π*`          donor -> acceptor           -> npi
      `π,π-π*,π*`     (π,π) -> (π*,π*)            -> dou
      `n²,π*²`        squared on both sides       -> dou
      `σ,2p_{x,y}`    acceptor's OWN comma        -> s2p, NOT three parts

    The last two lines are why this cannot just count commas: a comma
    separates donor from acceptor in one label and the degenerate
    components of a single acceptor in another. Where a `-` (the tables'
    arrow) is present it settles the split; where it is not, the donor is
    the first part and everything after it is one acceptor.

    Deliberately conservative -- anything it cannot read confidently comes
    back '' and is recorded unmatched rather than paired on a guess.
    """
    c = _ascii(character).replace(" ", "").lower().rstrip(")")
    if not c:
        return ""
    # squared donor and acceptor: a two-electron promotion written n2 -> p*2
    if re.search(r"[²2],", c) and c.endswith(("²", "2")):
        return "dou"
    if "-" in c:
        left, right = c.split("-", 1)
        # two donors promoted into two acceptors
        if left.count(",") >= 1 and right.count(",") >= 1:
            return "dou"
        donor, acceptor = left, right
    else:
        parts = c.split(",")
        if len(parts) < 2:
            return ""
        donor, acceptor = parts[0], ",".join(parts[1:])
    d = ("n" if donor.startswith("n") else
         "p" if donor.startswith("p") else
         "s" if donor.startswith("s") else "")
    if not d or donor.startswith("s*") or donor.startswith("p*"):
        return ""
    m = re.match(r"([3-5])([spd])", acceptor)
    if m:
        return d + m.group(1) + m.group(2)
    if acceptor.startswith("p"):
        return d + "pi"
    if acceptor.startswith("s*"):
        return d + "si"
    return ""


def norm_term(label):
    """`^1B_{3g}` / `1A''` / `3Σ+u` -> a comparable (mult, term) pair."""
    s = _ascii(label).replace("^", "").replace("{", "").replace("}", "")
    s = s.replace("_", "").replace("'", "'").replace("’", "'")
    m = re.match(r"^(\d)(.*)$", s.strip())
    if not m:
        return None, s.strip().lower()
    return int(m.group(1)), m.group(2).strip().lower().replace(" ", "")


_CACHE = {}


def quest_entries(canonical_name):
    """All quest_json entries for one cas/docx molecule."""
    if canonical_name in _CACHE:
        return _CACHE[canonical_name]
    want = QUEST_NAME_OVERRIDE.get(canonical_name)
    hits = []
    for p in glob.glob(os.path.join(QUEST_DIR, "*", "*.json")):
        stem = os.path.basename(p)[:-5]
        key = stem.lower().replace("-", "_")
        if (want and stem == want) or (not want and key == canonical_name.lower().replace("-", "_")):
            hits = json.load(open(p))
            break
    _CACHE[canonical_name] = hits
    return hits


def state_key(mult, term, character):
    return (mult, norm_term("%d%s" % (mult, term))[1], char_class(character))


def pair_molecule(canonical_name, docx_states):
    """Pair a molecule's docx states to quest_json entries, or refuse.

    Takes the WHOLE molecule at once, not one state at a time, because
    uniqueness is a property of the molecule: a key that is unique on the
    quest side can still be shared by two docx rows, and pairing each of
    them to the same entry silently scores one of them against the other's
    reference. Measured on this sweep, doing it per-state produced ten
    docx/quest CASSCF disagreements of up to 1.4 eV -- every one of them a
    mis-pairing, not a parse error (the values had already matched
    cas/json exactly, 86/86).

    So a pair is returned only when the (multiplicity, term, character
    class) key is a singleton on BOTH sides. Anything else comes back as
    a reason string, to be resolved per spec against the docx ordinal and
    footnote rather than guessed. CLAUDE.md: a wrongly matched state costs
    coverage AND poisons the error; an unmatched one only costs coverage.

    docx_states: [{mult, term, character, ...}, ...]
    -> [(entry_or_None, reason), ...] parallel to docx_states
    """
    entries = quest_entries(canonical_name)
    q_by_key = {}
    for e in entries:
        em, et = norm_term(e.get("State") or "")
        if em is None:
            continue
        q_by_key.setdefault((em, et, (e.get("Type") or "").strip()), []).append(e)

    d_count = {}
    for d in docx_states:
        d_count[state_key(d["mult"], d["term"], d["character"])] = \
            d_count.get(state_key(d["mult"], d["term"], d["character"]), 0) + 1

    out = []
    for d in docx_states:
        k = state_key(d["mult"], d["term"], d["character"])
        if not entries:
            out.append((None, "no quest_json file for %s" % canonical_name))
            continue
        if not k[2]:
            out.append((None, "character %r not classifiable" % d["character"]))
            continue
        cands = q_by_key.get(k, [])
        if not cands:
            out.append((None, "no quest_json state with mult=%d term=%s type=%s" % k))
        elif len(cands) > 1:
            out.append((None, "%d quest_json states share mult=%d term=%s type=%s" % ((len(cands),) + k)))
        elif d_count[k] > 1:
            out.append((None, "%d docx rows share mult=%d term=%s type=%s -- ordinal needed" % ((d_count[k],) + k)))
        else:
            out.append((cands[0], ""))
    return out


def find_reference(canonical_name, mult, term, character):
    """Single-state convenience wrapper. Only safe when the caller already
    knows this state's key is unique within its molecule -- otherwise use
    pair_molecule(), which can see the docx-side collisions this cannot."""
    cls = char_class(character)
    want_term = norm_term("%d%s" % (mult, term))[1]
    cands = []
    for e in quest_entries(canonical_name):
        em, et = norm_term(e.get("State") or "")
        if em == mult and et == want_term:
            cands.append(e)
    if len(cands) == 1:
        return cands[0]
    if not cands:
        return None
    # Several states share this multiplicity and irrep -- which is the norm,
    # not the exception (CLAUDE.md: a valence n->pi* and a Rydberg n->3p can
    # both be the second A2 singlet). Discriminate on character.  An exact
    # Type match wins outright; quest_json's own "n.d." (character not
    # determined) is only a fallback, never allowed to tie with a real match,
    # or it would match everything of the same symmetry.
    if cls:
        exact = [e for e in cands if (e.get("Type") or "").strip() == cls]
        if len(exact) == 1:
            return exact[0]
        if exact:
            cands = exact
    return {"_ambiguous": len(cands), "candidates": cands}


def tbe(entry):
    if not entry or "_ambiguous" in entry:
        return None
    v = entry.get("TBE/AVTZ")
    return float(v) if isinstance(v, (int, float)) else None


# --------------------------------------------------------------------------
# QUESTDB's own state qualifiers, needed to aggregate the way the paper does.
#
# ct5c00975 S3.4.1 reports its method statistics over "all safe TBEs,
# excluding the genuine double excitations", so any figure meant to be
# comparable with the paper's (SA-CASSCF MAE 0.49 eV, the PT2 methods ~0.11 eV)
# has to apply both filters.  Both qualifiers live in quest_json and neither
# was being read.
# --------------------------------------------------------------------------

def pct_t1(entry):
    """%T1 (single-excitation percentage) at CC3, or None where not reported.

    None is the COMMON case and does not mean "no double character": %T1 is
    reported for the MAIN subset only (905 of 927 entries) and is absent from
    every RAD, CHROM, BIO and TM entry.  Callers must treat None as unknown,
    never as "single" -- doing the latter would silently declare all 281 open-
    shell radicals free of double-excitation character.
    """
    if not entry or "_ambiguous" in entry:
        return None
    for k in ("%T1 [CC3/AVTZ]", "%T1 [CC3/AVDZ]"):
        v = entry.get(k)
        if isinstance(v, (int, float)):
            return float(v)
    return None


def is_safe(entry):
    """True/False from QUESTDB's ~50 meV safety flag; None where unflagged.

    The paper declines to flag CHROM and BIO at all (S2.4), so None here means
    "QUESTDB did not rate this one", not "unsafe".  An unsafe TBE is not
    reliable to the 0.05 eV chemical-accuracy threshold, so scoring against it
    mixes the reference's own uncertainty into our residual.
    """
    if not entry or "_ambiguous" in entry:
        return None
    v = (entry.get("Safe ? (~50 meV)") or "").strip().upper()
    return True if v == "Y" else (False if v == "N" else None)


def double_class(entry):
    """'GD' | 'PD' | 'single' | None, by QUESTDB's own %T1 criterion (S2.2).

    GD (genuine double) is the paper's hard definition: %T1 < 50%, "with most
    cases close to 0%".  The PD (partial double) band is described only
    loosely -- "typically present %T1 values in the range 60-80%" -- so it is
    reported, never used as a filter; the paper's aggregates exclude GD alone.
    None means %T1 was not reported for this state (see pct_t1).

    This supersedes the two proxies previously used in this sweep -- the docx
    two-electron character notation and the docx double footnote marker --
    which appeared to contradict each other (zero overlap) only because they
    cover DIFFERENT subsets: the character notation catches MAIN's closed-shell
    two-electron labels, the footnote marker catches RAD, and %T1 exists for
    MAIN alone.  They are complementary, not competing; %T1 is authoritative
    where it exists, and the footnote marker remains the only signal for RAD.
    """
    t = pct_t1(entry)
    if t is None:
        return None
    return "GD" if t < 50.0 else ("PD" if t <= 80.0 else "single")


_TBE_IDX = {}


def entry_by_tbe(canonical_name, tbe_value):
    """Recover the quest_json entry behind an already-scored row, or None.

    benchmark_results.csv stores a state's TBE but not its %T1 or safety flag,
    so the qualifiers have to be joined back on.  The TBE VALUE is the key: it
    was written by this module in the first place, so the join recovers the
    same entry rather than re-deciding a pairing -- deliberately NOT a second
    attempt at matching by label, which would be a fresh chance to mis-pair.

    Refuses (returns None) where two states of one molecule share a TBE to
    3 dp, which happens for 8 entries across benzonitrile, carbon_dimer,
    adenine and guanine.  There the value does not identify a state, and a
    silent pick would attribute one state's %T1 to another.
    """
    key = QUEST_NAME_OVERRIDE.get(canonical_name, canonical_name)
    if key not in _TBE_IDX:
        idx, dupes = {}, set()
        for e in quest_entries(canonical_name):
            v = e.get("TBE/AVTZ")
            if not isinstance(v, (int, float)):
                continue
            r = round(float(v), 3)
            if r in idx:
                dupes.add(r)
            idx[r] = e
        for r in dupes:
            idx.pop(r, None)
        _TBE_IDX[key] = idx
    try:
        return _TBE_IDX[key].get(round(float(tbe_value), 3))
    except (TypeError, ValueError):
        return None
