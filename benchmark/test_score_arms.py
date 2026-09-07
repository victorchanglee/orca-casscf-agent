"""Known-pass / known-fail cases for score_arms.py.

CLAUDE.md: never trust a fresh scoring/comparison script without running it
against at least one known-correct and one known-wrong case first. The
character cases below are real strings taken from the reference and from all
three arms' banked rows - self-invented ones hide exactly the false positives
this parser had (it read 's1' as a sigma donor and the 'O' in 'n(O)->pi*' as
the acceptor).
"""
import csv, os, sys, collections

ROOT = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, ROOT)
from score_arms import (character, normalize, ref_irrep, state_class,   # noqa: E402
                        term_symbol, load_reference, ARMS)

fails = []
def check(name, got, want):
    if got != want:
        fails.append(f'{name}: got {got!r}, want {want!r}')

# --- normalization: punctuation and encoding, not just case ----------------
check("normalize('1B2(π,π*)')", normalize('1B2(π,π*)'), '1b2_pi_pi*')
check("normalize('n(O)→pi*')", normalize('n(O)→pi*'), 'n_o_pi*')
check("normalize keeps the star", normalize('pi*') , 'pi*')

# --- character, on REAL strings from the reference and each arm ------------
for text, want in [
    # reference labels
    ("1A''(n->pi*)",              ('V', 'npi', '1')),
    ('1B2(π,π*)',                 ('V', 'ppi', '1')),
    ('1B2(n_3s)_rydberg',         ('R', 'n3s', '1')),
    ('3A2(π,3s)',                 ('R', 'p3s', '1')),
    ('1A1(pi,3px)',               ('R', 'p3p', '1')),
    ('1Ag(n2_π*2)',               ('V', 'dou', '2')),
    ('1Ag(pi,pi-pi*,pi*)',        ('V', 'dou', '2')),   # a double with no word 'double'
    ('S2 (sigma -> pi*)',         ('V', 'spi', '1')),
    # arm banked strings
    ('S1 (n -> pi*)',             ('V', 'npi', '1')),
    ('n(O)→pi* (root 1 mult 1)',  ('V', 'npi', '1')),   # atom label between donor/acceptor
    ('n?(O)→pi*',                 ('V', 'npi', '1')),
    ('T2 pi -> pi*; triplet',     ('V', 'ppi', '1')),
    ('pi→sigma* (root 3 mult 1)', ('V', 'psig', '1')),
    ('S RYDBERG singlet single',  ('R', '', '1')),      # class known, orbitals not
    # Real arm strings that repeat the transition in prose. The label states
    # 'single (rank 1)'; counting donor/acceptor tokens over the whole string
    # sees n and pi* twice and used to call these doubles, which then paired
    # against doubly-excited references for -2.9 to -4.6 eV residuals.
    ('S1 (n -> pi*) singlet single (rank 1); 22211 wt 0.977; the HONO n->pi* band',
     ('V', 'npi', '1')),
    ('S1 (n -> pi*) singlet single; 221210, MO12(n)->MO14(pi*)', ('V', 'npi', '1')),
    ('T1 (n -> pi*) triplet single (rank 1); 2222221100 wt 0.862; MO20 n(in-plane, '
     '81.7% N) -> MO21 pi* (py 65.2%)', ('V', 'npi', '1')),
    ('S2 (n -> pi*) singlet single (rank 1); 22221010 wt 0.778; n- donor into the '
     'second pi*; rank-2 weight 0.160', ('V', 'npi', '1')),
    # a genuine double still classifies as one, by word and by counting
    ('1 DOUBLE singlet DOUBLE (rank 2)', ('V', 'dou', '2')),
    ('S3 DOUBLE (n^2 -> pi*^2)', ('V', 'dou', '2')),
    # must NOT invent a character
    ('T4 triplet',                ('', '', '')),
    ('valence single',            ('', '', '1')),
    ('1Delta(ScF)_A2component',   ('', '', '')),        # 'ScF' is a molecule, not sigma
    ('mult 3 root 1',             ('', '', '')),
]:
    check(f'character({text!r})', character(text), want)

check("ref_irrep(\"1A''(n->pi*)\")", ref_irrep("1A''(n->pi*)"), "a''")

# --- term symbols: the only channel the two sides share on TM/linear -------
for label, mult, want in [
    ('1Delta(ScF)_A2component', '1', ('1', 'delta')),
    ('3Pi(ScF)', '3', ('3', 'pi')),
    ('1Sigma+(ScF)', '1', ('1', 'sigma+')),
    ('1Delta (degenerate pair), pi -> sigma*', '1', ('1', 'delta')),
    ('4Sigma-(pi_pi*)', '4', ('4', 'sigma-')),
    ('1Pi(ScF)', '3', None),        # multiplicity prefix must agree with the block
    ('1A1(pi,3px)', '1', None),     # an irrep, not a term
    ('1B2u(pi_pi*)', '1', None),
    ('T3 triplet', '3', None),
]:
    check(f'term_symbol({label!r}, {mult})', term_symbol(label, mult), want)
check("ref_irrep('2Pi(pi_sigma)')", ref_irrep('2Pi(pi_sigma)'), '')   # a term, not an irrep
check("state_class TM wins", state_class('sco', 'V', 'dou'), 'TM')
check("state_class Double", state_class('furan', 'V', 'dou'), 'Double')
check("state_class Rydberg", state_class('furan', 'R', 'p3s'), 'Rydberg')
check("state_class blank when no character", state_class('furan', '', ''), '')

# --- the parser against the reference's own curated type column ------------
refs = load_reference()
stated = [r for r in refs if r['type'].strip() and r['type'].strip() != 'n.d.'
          and character(r['state_label'])[1]]
agree = sum(1 for r in stated if character(r['state_label'])[1] == r['type'].strip())
rate = 100 * agree / len(stated)
if rate < 94.0:
    fails.append(f'label parser vs reference type column: {rate:.1f}% agree '
                 f'({agree}/{len(stated)}), expected >= 94%')

# --- structural invariants of the generated files --------------------------
def rows(arm):
    return list(csv.DictReader(open(os.path.join(ROOT, f'audit_{arm}.csv'))))

n_master = len(refs)
for arm in ARMS:
    rs = rows(arm)
    paired = [r for r in rs if r['record_type'] == 'PAIRED']

    # THE defect this scorer exists to not repeat
    bad = [r for r in paired if r['arm_mult'] != r['benchmark_mult']]
    check(f'{arm}: no spin-mismatched pairs', len(bad), 0)

    # every master reference state is accounted for exactly once
    ref_side = [r for r in rs if r['record_type'] in ('PAIRED', 'REF_UNMATCHED')]
    check(f'{arm}: all master reference states accounted for', len(ref_side), n_master)
    seen = collections.Counter((r['benchmark_mol_id'], r['benchmark_state_label'])
                               for r in ref_side)
    check(f'{arm}: no reference state appears twice',
          [k for k, v in seen.items() if v > 1], [])

    # no computed state used twice
    seen_c = collections.Counter(
        (r['arm_mol_id'], r['arm_state_label'], r['arm_sc_nevpt2_eV'])
        for r in rs if r['arm_mol_id'])
    check(f'{arm}: no computed state appears twice',
          [k for k, v in seen_c.items() if v > 1], [])

    # a pair never crosses molecules, and never pairs across an exact type
    for r in paired:
        if (r['benchmark_mol_id']
                and not r['benchmark_mol_id'].lower().startswith(r['molecule'].lower())):
            fails.append(f'{arm}: cross-molecule pair {r["molecule"]}/{r["benchmark_mol_id"]}')
            break
    for r in paired:
        if r['pairing'] == 'term+mult' and r['arm_term'] != r['benchmark_term']:
            fails.append(f'{arm}: term+mult pair with different terms '
                         f'({r["arm_term"]} vs {r["benchmark_term"]})')
            break
    for r in paired:
        if (r['pairing'] == 'type+mult' and r['arm_type'] and r['benchmark_type']
                and r['arm_type'] != r['benchmark_type']):
            fails.append(f'{arm}: type+mult pair with different types '
                         f'({r["arm_type"]} vs {r["benchmark_type"]})')
            break
    # "mult only" must never be used where either side states a character
    for r in paired:
        if r['pairing'] == 'mult only' and (
                r['arm_type'] or r['benchmark_type']
                or r['arm_term'] or r['benchmark_term']
                or ((r['V_R'] or r['arm_V_R']) and r['state_class'] != 'TM')):
            fails.append(f'{arm}: "mult only" used on a state with character '
                         f'({r["molecule"]} {r["benchmark_state_label"]})')
            break

def find(arm, **kw):
    for r in rows(arm):
        if all(r[k] == v for k, v in kw.items()):
            return r
    return None

# --- known-WRONG under the previous scorer, must not recur -----------------
# naphthalene's only reference is a SINGLET at 6.958; decision computed a triplet
# at 3.38. The previous pairing matched them for a -3.58 eV residual.
for r in rows('decision'):
    if r['molecule'] == 'naphthalene' and r['record_type'] == 'PAIRED':
        check('decision/naphthalene: the singlet reference pairs to a singlet',
              r['arm_mult'], '1')
        check('  ... and the arm DID compute triplets that must stay unpaired',
              r['benchmark_mult'], '1')
# the triplets decision computed for naphthalene must all be left unpaired
trip = [r for r in rows('decision') if r['molecule'] == 'naphthalene'
        and r['record_type'] == 'COMPUTED_UNPAIRED' and r['arm_mult'] == '3']
check('decision/naphthalene: computed triplets left unpaired', bool(trip), True)

# benzoquinone: all six references are singlets; decision computed T1/T2/T3.
for r in rows('decision'):
    if r['molecule'] == 'benzoquinone' and r['record_type'] == 'PAIRED':
        check('decision/benzoquinone pair is singlet-singlet', r['arm_mult'], '1')

# --- known-CORRECT --------------------------------------------------------
r = find('decision', molecule='acetaldehyde', record_type='PAIRED', benchmark_mult='1')
check('decision/acetaldehyde singlet n->pi* pairs to the singlet reference',
      (r or {}).get('benchmark_state_label'), "1A''(n->pi*)")
check('  ... by character, not energy order', (r or {}).get('pairing'), 'type+mult')
check('  ... residual', (r or {}).get('residual_eV'), '-0.2497')

r = find('decision', molecule='acetaldehyde', record_type='PAIRED', benchmark_mult='3')
check('decision/acetaldehyde triplet n->pi* pairs to the triplet reference',
      (r or {}).get('benchmark_state_label'), "3A''(n_pi*)")

# --- no Double pair may be a single scored against a double ----------------
for arm in ARMS:
    for r in rows(arm):
        if (r['record_type'] == 'PAIRED' and r['state_class'] == 'Double'
                and r['arm_rank'] and r['arm_rank'] != '2'):
            fails.append(f'{arm}: rank-{r["arm_rank"]} state paired to a double '
                         f'({r["molecule"]} {r["benchmark_state_label"]})')
            break

# --- a ground state is never an excited reference --------------------------
# 16 pairs put a computed dE ~ 0 against references at 2.3-7.1 eV, several
# labelled GROUND_DEGENERATE_PARTNER or 'X 2Pi' by the arm itself.
for arm in ARMS:
    for r in rows(arm):
        if (r['record_type'] == 'PAIRED' and r['arm_sc_nevpt2_eV']
                and abs(float(r['arm_sc_nevpt2_eV'])) < 0.05):
            fails.append(f'{arm}: ground state paired to an excited reference '
                         f'({r["molecule"]} {r["benchmark_state_label"]} '
                         f'ref={r["benchmark_sc_nevpt2_eV"]})')
            break

print('\n'.join(f'FAIL  {f}' for f in fails) if fails else 'all checks passed')
sys.exit(1 if fails else 0)
