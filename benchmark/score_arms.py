"""Score each arm's extracted results against the master reference.

Input   results_<arm>.csv          (extracted from runs/, one row per state)
        questdb_sc_nevpt2_reference.csv   (the master reference, the only one)
Output  scored_<arm>.csv           (one row per pairing slot)
        audit_<arm>.csv            (the same, with provenance and audit flags)

Only ACCEPTED-attempt states are eligible. A rule-E revert leaves the last
attempt a rejected trial, so scoring "whatever finished last" scores a
calculation the arm itself did not accept.

PAIRING
-------
Multiplicity is a HARD GATE and is never relaxed. The previous pairing did
not use it and put computed triplets against singlet references in 21-32% of
its pairs; that is the defect this scorer exists to not repeat.

Character is compared derived-to-derived: the same parser runs on the
reference's own state_label and on the arm's banked ci_character, so the two
sides are described in one vocabulary rather than one side's column being
trusted against the other side's prose. Where the reference's `type` column
is filled it is used to VALIDATE that parser (see test_score_arms.py), not
bypassed.

Pairing runs as a ladder, strongest evidence first, each level consuming the
pairs it makes before the next runs. Within a level, remaining candidates are
paired ascending in energy - which is only safe because the level above has
already fixed molecule, multiplicity and character.

  irrep+type+mult   both sides name an irrep and it agrees, and type agrees
  type+mult         donor/acceptor character agrees exactly (npi != ppi)
  class+mult        coarse class only (Single/Double/Rydberg), where one
                    side's character is too vague for an exact type
  mult only         NEITHER side states a character; molecule and spin are
                    the only constraints. Weakest, reported separately, and
                    never used where the reference does name a character.

Unpaired outcomes are recorded, never quietly dropped:
  NOT_COMPUTED              a reference with no like-character counterpart
  DROPPED_no_reference      a computed state the reference does not list
  UNIDENTIFIED_no_character a computed state carrying no character at all,
                            so nothing but energy could pair it
"""
import csv, os, re, sys, collections

ROOT = os.path.dirname(os.path.abspath(__file__))
ARMS = ['decision', 'baseline']
TM_MOLS = {'cucl', 'scf', 'sco', 'scs', 'zno', 'zns'}
# Below this a computed state is the block's ground state, not an excitation.
# The master reference's lowest excitation energy is 0.293 eV.
GROUND_STATE_EV = 0.05

# ---------------------------------------------------------------- character
GREEK = {'π': 'pi', 'σ': 'sigma', 'Π': 'pi', 'Σ': 'sigma', 'δ': 'delta',
         '→': '->', '−': '-', '–': '-', '’': "'", '“': '"', '”': '"'}

def normalize(text):
    """Lowercase and fold typographic/greek variants to ASCII.

    CLAUDE.md: normalize punctuation and encoding, not just case, before
    comparing any structural label from two sources - the reference writes
    'π,π*' where an arm writes 'pi->pi*', and lowercasing alone leaves them
    different strings.
    """
    if not text:
        return ''
    for k, v in GREEK.items():
        text = text.replace(k, v)
    text = text.lower()
    # Everything that separates two orbital names becomes one separator:
    # arrows, commas, hyphens, semicolons, slashes, brackets, whitespace.
    # '*' and '?' are NOT separators - 'pi*' is an acceptor and 'pi' is a
    # donor, so stripping the star silently turns one into the other.
    text = text.replace('->', '_')
    text = re.sub(r"[^a-z0-9*?']+", '_', text)
    return re.sub(r'_+', '_', text).strip('_')

SHELL_RE = re.compile(r'^([34])([spd])[xyz]?\d*$')
DOUBLE_RE = re.compile(r'double|\bpd\b|_pd_|n2_pi\*2|pi\*2')

# A donor/acceptor token is the ORBITAL NAME itself, not any word starting
# with the same letter: 's1' and 'scf' are a root label and a molecule, not
# sigma donors, and 'n(O)' puts an atom label between the donor and the
# acceptor. So both sides are matched exactly, and the pair is looked for
# anywhere in the string rather than at its first and last token.
DONOR_RE    = re.compile(r"^(n|pi|sigma|d)\??\d?[a-z]?$")
ACCEPTOR_RE = re.compile(r"^(pi\*|sigma\*|[34][spd][xyz]?\d*|pi|sigma|n|d)\??\d?$")

def _token_donor(tok):
    if not DONOR_RE.match(tok): return ''
    if tok.startswith('n'):     return 'n'
    if tok.startswith('pi'):    return 'p'
    if tok.startswith('sigma'): return 's'
    if tok.startswith('d'):     return 'd'
    return ''

def _token_acceptor(tok):
    if not ACCEPTOR_RE.match(tok): return ''
    m = SHELL_RE.match(tok)
    if m:                        return m.group(1) + m.group(2)
    if tok.startswith('pi*'):    return 'pi'
    if tok.startswith('sigma*'): return 'sig'
    if tok.startswith('pi'):     return 'pi_'
    if tok.startswith('sigma'):  return 'sig_'
    if tok.startswith('n'):      return 'n'
    if tok.startswith('d'):      return 'd'
    return ''

def character(text):
    """(V_R, type, rank) from any character prose, in one shared vocabulary.

    Blank type means "not stated", never a guess. V_R can be known while type
    is not - a label reading only 'S RYDBERG' fixes the class without naming
    the orbitals, which is exactly what the class+mult pairing level is for.
    """
    if not text:
        return '', '', ''
    norm = normalize(text)
    toks = [t for t in norm.split('_') if t]

    rank = ''
    if DOUBLE_RE.search(norm):
        rank = '2'
    elif 'single' in norm or re.search(r'rank_1(?!\d)', norm):
        rank = '1'
    # A double is also written by naming two donors and two acceptors, e.g.
    # '1Ag(pi,pi->pi*,pi*)', with no word 'double' anywhere. This counting is
    # a LAST RESORT and only runs when the text states no rank at all.
    #
    # It must never override an explicit 'single'/'rank 1'. Arm prose repeats
    # the transition outside the label - 'S1 (n -> pi*) singlet single (rank
    # 1); 22211 wt 0.977; the HONO n->pi* band' names n and pi* twice - so
    # counting over the whole string promoted six singly-excited states to
    # doubles, which then paired against doubly-excited references for
    # residuals of -2.9 to -4.6 eV. An explicit statement of rank wins.
    if not rank:
        toks_all = [t for t in norm.split('_') if t]
        if (sum(1 for t in toks_all if _token_donor(t)) >= 2
                and sum(1 for t in toks_all if _token_acceptor(t) and '*' in t) >= 2):
            rank = '2'
    if rank == '2':
        return 'V', 'dou', '2'

    is_ryd = 'rydberg' in norm or 'diffuse' in norm
    for i, a in enumerate(toks):
        donor = _token_donor(a)
        if not donor:
            continue
        for b in toks[i + 1:]:
            acceptor = _token_acceptor(b)
            if not acceptor:
                continue
            vr = 'R' if (SHELL_RE.match(b) or is_ryd) else 'V'
            if 'mixed' in norm:
                vr = 'M'
            return vr, f'{donor}{acceptor}', (rank or '1')
        break
    return ('R' if is_ryd else ''), '', rank

def state_class(molecule, vr, typ):
    if molecule.lower() in TM_MOLS: return 'TM'
    if typ == 'dou':                return 'Double'
    if vr == 'R':                   return 'Rydberg'
    if vr:                          return 'Single'
    return ''

IRREP_RE = re.compile(r'^\s*\d*_?\d*\s*([A-Za-z][A-Za-z0-9]*(?:\'{1,2}|"|\+|-)?)')

def ref_irrep(label):
    """Irrep as the reference writes it, e.g. 1A''(n->pi*) -> a''."""
    m = IRREP_RE.match(label)
    if not m: return ''
    tok = m.group(1).lower()
    return '' if tok in ('sigma', 'pi', 'delta', 'phi') else tok

# A Lambda term symbol (Sigma+/Sigma-/Pi/Delta/Phi) with its spin multiplicity.
# Both sides print these for linear molecules - the reference as '1Delta(ScF)',
# decision as '1Delta (degenerate pair)' - and it is the only identification
# channel the two share there: the reference's parenthetical is the MOLECULE,
# not a transition, so no character can be parsed from it, and no arm writes a
# metal-shell transition in the reference's '4s3d' vocabulary. CLAUDE.md ranks
# degeneracy/term identification strongest where no irrep is available.
TERM_RE = re.compile(r'(?<![a-z0-9])([1-9])\s*(sigma[+-]?|pi|delta|phi|gamma)'
                     r'(?![a-z])', re.I)

def term_symbol(label, mult=None):
    """('3','pi') from '3Pi(ScF)' or '3Pi (degenerate pair)'; None if absent.

    The multiplicity prefix must agree with the block multiplicity when one is
    given - otherwise '1Pi' inside a triplet block is a transcription of
    something else, not this state.
    """
    if not label:
        return None
    for m in TERM_RE.finditer(label.replace('Σ', 'Sigma').replace('Π', 'Pi')
                              .replace('Δ', 'Delta').replace('Φ', 'Phi')):
        pre, term = m.group(1), m.group(2).lower()
        if mult is not None and pre != str(mult):
            continue
        return pre, term
    return None

def norm_irrep(x):
    return re.sub(r'[_\s]', '', (x or '').lower())

# ------------------------------------------------------------------ loading
def load_reference():
    rows = list(csv.DictReader(open(os.path.join(ROOT, 'questdb_sc_nevpt2_reference.csv'))))
    for r in rows:
        vr, typ, rank = character(r['state_label'])
        r['_vr'] = (r['V_R'].strip() or vr)
        # The curated column wins where it is filled, but a disagreement with
        # the label is recorded rather than hidden: some of them are the
        # column being wrong (pyrrole__s03 1B2(pi,pi*) is typed p3p).
        r['_type'] = (r['type'].strip() or typ)
        r['_type_from_label'] = typ
        r['_type_conflict'] = bool(typ and r['type'].strip()
                                   and typ != r['type'].strip())
        r['_rank'] = rank
        r['_irrep'] = ref_irrep(r['state_label'])
        r['_term'] = term_symbol(r['state_label'], r['mult'])
        r['_class'] = state_class(r['molecule'], r['_vr'], r['_type'])
        r['_eV'] = float(r['published_sc_nevpt2_eV']) if r['published_sc_nevpt2_eV'] else None
    return rows

def load_arm(arm):
    """Eligible computed states: the accepted attempt, PLUS every state the
    arm itself banked wherever it lives.

    "Accepted attempt" alone is the wrong unit for these runs. Rule E splits a
    molecule's states across separate calculations - CLAUDE.md: "A molecule is
    not the unit of work" - and those land in different attempt directories,
    only one of which a gbw pointer can name. Measured, 66% of the energies
    arm's banked states sit outside its accepted attempt (decision 25%, baseline
    10%): acetone's pi->pi* and n(O)->sigma* are in attempt_03 while
    attempt_02 holds the accepted n->pi* pair. Scoring only the accepted
    attempt discarded two thirds of that arm's own accepted work.

    A banked state can match more than one attempt (the same state recomputed
    at 1 meV), so banked states are deduplicated by their banked label,
    preferring the accepted attempt and otherwise the latest attempt.
    Unbanked states stay restricted to the accepted attempt - admitting them
    from every attempt would multiply each root by however many times it was
    recomputed.
    """
    # A computed state at dE ~ 0 is the ground state of its block, or a
    # partner degenerate with it - not an excited state, and never a
    # counterpart for any reference row (the master reference's lowest
    # excitation is 0.293 eV, so nothing there can be matched by one).
    # Left eligible, 16 of them paired against references at 2.3-7.1 eV,
    # including states the arms had themselves labelled
    # 'GROUND_DEGENERATE_PARTNER' and 'X 2Pi' - X being the spectroscopic
    # notation for the ground state. Visible instantly as a row of points on
    # y = 0 in the parity plot; invisible in any aggregate.
    raw = [r for r in csv.DictReader(open(os.path.join(ROOT, f'results_{arm}.csv')))
           if r['computed_sc_nevpt2_eV']
           and abs(float(r['computed_sc_nevpt2_eV'])) >= GROUND_STATE_EV]
    rows, banked = [], collections.defaultdict(list)
    for r in raw:
        if r['banked_match'] == 'EXACT':
            banked[(r['mol_id'], r['banked_state_label'])].append(r)
        elif r['is_accepted_attempt'] == 'TRUE':
            rows.append(r)
    for group in banked.values():
        group.sort(key=lambda r: (r['is_accepted_attempt'] == 'TRUE', r['attempt']))
        rows.append(group[-1])
    for r in rows:
        vr, typ, rank = character(f"{r['banked_state_label']} {r['banked_ci_character']}"
                                  if r['banked_match'] == 'EXACT' else '')
        r['_vr'], r['_type'], r['_rank'] = vr, typ, rank
        r['_irrep'] = norm_irrep(r['irrep'])
        r['_term'] = term_symbol(
            f"{r['banked_state_label']} {r['banked_ci_character']}"
            if r['banked_match'] == 'EXACT' else '', r['mult'])
        r['_class'] = state_class(r['molecule'], vr, typ)
        r['_eV'] = float(r['computed_sc_nevpt2_eV'])
    return rows

# ------------------------------------------------------------------ pairing
def pair_molecule(refs, comps):
    """Ladder of pairing levels. Returns [(ref, comp, evidence)] plus leftovers.

    Within a level both sides are sorted by energy and zipped - ASCENDING,
    not nearest-neighbour. Nearest-neighbour minimises the residual by
    construction, which flatters the result and hides exactly the failure
    this is meant to expose: where a reference lists a curated subset, the
    arm's lowest state of that class gets assigned to the reference's lowest
    listed one and the residual comes out large and negative. That is a
    finding, not something to tune away.
    """
    pairs, used_r, used_c = [], set(), set()

    def run(level, key_r, key_c):
        groups = collections.defaultdict(lambda: ([], []))
        for i, r in enumerate(refs):
            if i in used_r: continue
            k = key_r(r)
            if k is not None: groups[k][0].append((i, r))
        for j, c in enumerate(comps):
            if j in used_c: continue
            k = key_c(c)
            if k is not None: groups[k][1].append((j, c))
        for k, (rs, cs) in groups.items():
            rs.sort(key=lambda ir: (ir[1]['_eV'] if ir[1]['_eV'] is not None else 0))
            cs.sort(key=lambda jc: jc[1]['_eV'])
            for (i, r), (j, c) in zip(rs, cs):
                used_r.add(i); used_c.add(j)
                pairs.append((r, c, level))

    # Every key begins with multiplicity: the HARD GATE, never relaxed.
    run('irrep+type+mult',
        lambda r: (r['mult'], r['_irrep'], r['_type']) if r['_irrep'] and r['_type'] else None,
        lambda c: (c['mult'], c['_irrep'], c['_type']) if c['_irrep'] and c['_type'] else None)
    # A term symbol is a symmetry label, so it outranks a character type -
    # and it is the only channel shared on linear molecules and TM, where the
    # reference's type column is blank or in a vocabulary no arm writes.
    run('term+mult',
        lambda r: (r['mult'], r['_term']) if r['_term'] else None,
        lambda c: (c['mult'], c['_term']) if c['_term'] else None)
    run('type+mult',
        lambda r: (r['mult'], r['_type']) if r['_type'] else None,
        lambda c: (c['mult'], c['_type']) if c['_type'] else None)
    # Coarse class, where an exact type is not available on both sides.
    # TM is excluded: state_class returns 'TM' for those molecules whatever
    # the character, so a TM class match carries nothing the molecule did not
    # already say and would report energy-order pairing as character-backed.
    # Those fall through to 'mult only', which is what they actually are.
    run('class+mult',
        lambda r: (r['mult'], r['_class']) if r['_class'] and r['_class'] != 'TM' else None,
        lambda c: (c['mult'], c['_class']) if c['_class'] and c['_class'] != 'TM' else None)
    # neither side names a character: molecule and spin are all there is
    run('mult only',
        lambda r: r['mult'] if not r['_type'] and not r['_term']
                  and (not r['_vr'] or r['_class'] == 'TM') else None,
        lambda c: c['mult'] if not c['_type'] and not c['_term']
                  and (not c['_vr'] or c['_class'] == 'TM') else None)

    left_r = [r for i, r in enumerate(refs) if i not in used_r]
    left_c = [c for j, c in enumerate(comps) if j not in used_c]
    return pairs, left_r, left_c

# ------------------------------------------------------------------- output
SCORED = ['arm', 'molecule', 'arm_mol_id', 'arm_state_label', 'arm_derived_character',
          'arm_rank', 'arm_mult', 'arm_attempt', 'arm_sc_nevpt2_eV', 'arm_sa_casscf_eV',
          'benchmark_mol_id', 'benchmark_state_label', 'benchmark_mult',
          'benchmark_sc_nevpt2_eV', 'benchmark_sa_casscf_eV',
          'residual_eV', 'residual_casscf_eV', 'state_class', 'benchmark_type',
          'arm_type', 'V_R', 'arm_V_R', 'pairing']

AUDIT = SCORED + ['record_type', 'arm_irrep', 'benchmark_irrep', 'abs_residual_eV',
                  'arm_active_space', 'arm_state_average', 'arm_point_group',
                  'arm_banked_match', 'arm_banked_label', 'arm_out_file',
                  'benchmark_quest_state', 'benchmark_f_osc', 'benchmark_pct_T1_CC3',
                  'flag_spin_mismatch', 'flag_class_mismatch',
                  'flag_large_negative_residual', 'flag_weak_pairing',
                  'flag_arm_never_attempted_molecule',
                  'benchmark_type_from_label', 'flag_ref_type_label_conflict',
                  'arm_term', 'benchmark_term']

def row_for(arm, ref, comp, evidence):
    r = dict.fromkeys(AUDIT, '')
    r['arm'] = arm
    if ref:
        res = None
        if comp is not None and ref['_eV'] is not None:
            res = comp['_eV'] - ref['_eV']
        rcas = ''
        if comp is not None and comp['computed_sa_casscf_eV'] and ref['published_sa_casscf_eV']:
            rcas = f"{float(comp['computed_sa_casscf_eV']) - float(ref['published_sa_casscf_eV']):+.4f}"
        r.update(molecule=ref['molecule'], benchmark_mol_id=ref['mol_id'],
                 benchmark_state_label=ref['state_label'], benchmark_mult=ref['mult'],
                 benchmark_sc_nevpt2_eV=ref['published_sc_nevpt2_eV'],
                 benchmark_sa_casscf_eV=ref['published_sa_casscf_eV'],
                 state_class=ref['_class'], benchmark_type=ref['_type'], V_R=ref['_vr'],
                 benchmark_irrep=ref['_irrep'], benchmark_quest_state=ref['quest_state'],
                 benchmark_f_osc=ref['f_osc'], benchmark_pct_T1_CC3=ref['pct_T1_CC3'],
                 benchmark_type_from_label=ref['_type_from_label'],
                 flag_ref_type_label_conflict=str(ref['_type_conflict']).upper(),
                 benchmark_term=('' if not ref['_term'] else ''.join(ref['_term'])),
                 residual_eV=('' if res is None else f'{res:+.4f}'),
                 abs_residual_eV=('' if res is None else f'{abs(res):.4f}'),
                 residual_casscf_eV=rcas)
    if comp:
        # The master reference is authoritative for the molecule name; the
        # arms spell some of them differently (CuCl/cucl, CH/ch), which is
        # why grouping is case-insensitive. The arm's own spelling is kept
        # in arm_mol_id rather than overwriting the reference's here.
        r.update(arm_mol_id=comp['mol_id'],
                 arm_state_label=comp['state_label'],
                 arm_derived_character=comp['banked_ci_character'],
                 arm_rank=comp['_rank'], arm_mult=comp['mult'], arm_attempt=comp['attempt'],
                 arm_sc_nevpt2_eV=comp['computed_sc_nevpt2_eV'],
                 arm_sa_casscf_eV=comp['computed_sa_casscf_eV'],
                 arm_type=comp['_type'], arm_V_R=comp['_vr'], arm_irrep=comp['irrep'],
                 arm_active_space=comp['active_space'],
                 arm_state_average=comp['state_average'],
                 arm_point_group=comp['point_group_labels'],
                 arm_banked_match=comp['banked_match'],
                 arm_banked_label=comp['banked_state_label'],
                 arm_out_file=comp['out_file'],
                 arm_term=('' if not comp['_term'] else ''.join(comp['_term'])))
        if not r['molecule']:
            r['molecule'] = comp['molecule']
    r['pairing'] = evidence
    return r

def build(arm, refs):
    comps = load_arm(arm)
    arm_mols = {c['molecule'].lower() for c in comps}
    by_mol_r = collections.defaultdict(list)
    by_mol_c = collections.defaultdict(list)
    for x in refs:  by_mol_r[x['molecule'].lower()].append(x)
    for x in comps: by_mol_c[x['molecule'].lower()].append(x)

    # The master reference is authoritative for a molecule's NAME, not just
    # for its states. The arms spell some differently (CH/ch, ScF/scf, NO/no),
    # and grouping is case-insensitive - so without this, a molecule's paired
    # rows carry the reference's spelling while its leftover computed rows
    # carry the arm's, and one molecule reports as two.
    canonical = {k: v[0]['molecule'] for k, v in by_mol_r.items()}

    out = []
    for mol in sorted(set(by_mol_r) | set(by_mol_c)):
        pairs, left_r, left_c = pair_molecule(by_mol_r.get(mol, []), by_mol_c.get(mol, []))
        for ref, comp, ev in pairs:
            row = row_for(arm, ref, comp, ev)
            row['record_type'] = 'PAIRED'
            row['flag_spin_mismatch'] = str(ref['mult'] != comp['mult']).upper()
            row['flag_class_mismatch'] = str(bool(ref['_class'] and comp['_class']
                                                  and ref['_class'] != comp['_class'])).upper()
            row['flag_weak_pairing'] = str(ev == 'mult only').upper()
            row['flag_large_negative_residual'] = str(
                bool(row['residual_eV']) and float(row['residual_eV']) < -1.0).upper()
            out.append(row)
        for ref in left_r:
            row = row_for(arm, ref, None, 'NOT_COMPUTED (no like-character computed state)')
            row['record_type'] = 'REF_UNMATCHED'
            row['flag_arm_never_attempted_molecule'] = str(mol not in arm_mols).upper()
            out.append(row)
        for comp in left_c:
            why = ('UNIDENTIFIED_no_character' if not comp['_type']
                   else 'DROPPED_no_reference_counterpart')
            row = row_for(arm, None, comp, why)
            row['record_type'] = 'COMPUTED_UNPAIRED'
            row['molecule'] = canonical.get(mol, row['molecule'])
            out.append(row)

    order = {'PAIRED': 0, 'REF_UNMATCHED': 1, 'COMPUTED_UNPAIRED': 2}
    out.sort(key=lambda r: (r['molecule'].lower(), order[r['record_type']],
                            r['state_class'], r['benchmark_sc_nevpt2_eV'],
                            r['arm_sc_nevpt2_eV']))

    with open(os.path.join(ROOT, f'scored_{arm}.csv'), 'w', newline='') as fh:
        w = csv.DictWriter(fh, fieldnames=SCORED, extrasaction='ignore')
        w.writeheader(); w.writerows(out)
    with open(os.path.join(ROOT, f'audit_{arm}.csv'), 'w', newline='') as fh:
        w = csv.DictWriter(fh, fieldnames=AUDIT)
        w.writeheader(); w.writerows(out)
    return out

if __name__ == '__main__':
    refs = load_reference()
    # free validation: the label parser against the reference's own type column
    filled = [r for r in refs if r['type'].strip() and r['type'].strip() not in ('n.d.',)]
    agree = sum(1 for r in filled if character(r['state_label'])[1] == r['type'].strip())
    print(f'label-derived type vs reference type column: '
          f'{agree}/{len(filled)} = {100*agree/len(filled):.1f}% agree')
    print()
    for arm in ARMS:
        out = build(arm, refs)
        c = collections.Counter(r['record_type'] for r in out)
        ev = collections.Counter(r['pairing'] for r in out if r['record_type'] == 'PAIRED')
        spin = sum(1 for r in out if r['flag_spin_mismatch'] == 'TRUE')
        print(f'{arm}: {len(out)} rows  ' + '  '.join(f'{k}={v}' for k, v in sorted(c.items())))
        print('    pairing evidence: ' + '  '.join(f'{k}={v}' for k, v in ev.most_common()))
        print(f'    spin mismatches among pairs: {spin}')
