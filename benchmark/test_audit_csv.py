"""Known-pass / known-fail cases for make_audit_csv.py.

CLAUDE.md: never trust a fresh scoring/comparison script without running it
against at least one known-correct and one known-wrong case first.

make_audit_csv.py is SUPERSEDED (see its own docstring) - this test's unit
checks (derive_mult/RYD_PAT/klass) still pass, but the "generated files"
section below fails on today's audit_<arm>.csv (KeyError: 'ref_mol_id')
because that file is now written by score_arms.py, a different schema. That
is the schema mismatch, not a regression; see BENCHMARK.md.
"""
import csv, os, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from make_audit_csv import derive_mult, klass, RYD_PAT, ARMS

ROOT = os.path.dirname(os.path.abspath(__file__))
n_master = sum(1 for _ in csv.DictReader(
    open(os.path.join(ROOT, 'questdb_sc_nevpt2_reference.csv'))))
fails = []

def check(name, got, want):
    if got != want:
        fails.append(f'{name}: got {got!r}, want {want!r}')

# --- derive_mult: known-pass and known-fail spellings -----------------------
for label, want in [
    ('T1 (n -> pi*)', '3'), ('S1 (n -> pi*)', '1'), ('T3', '3'), ('S RYDBERG', '1'),
    ('pi→pi* (root 1 mult 3)', '3'), ('n(O)→pi* (root 0 mult 1)', '1'),
    ('D2 (d-d)', '2'), ('Q6 (quartet, degenerate pair a)', '4'),
    ('triplet', '3'), ('T (mixed)', '3'),
    ('valence', None),            # genuinely unstated - must not be guessed
    ('1 3Bu', None),              # leading digit is an ordinal, not a multiplicity
    ('Rydberg - acceptor MO21', None),
]:
    check(f'derive_mult({label!r})', derive_mult(label), want)

# --- RYD_PAT: the '4Sigma' false positive that this pattern had -------------
for text, want in [
    ('1B2(n_3s)_rydberg', True), ('1A1(n_3py)', True), ('T1 RYDBERG', True),
    ('acceptor MO21, diffuse wt 0.927', True), ('1Au(π,3px)', True),
    ('4Sigma-(pi_pi*)', False),   # 4S is not a 4s shell
    ('3Delta(ScF)', False), ('pi→sigma*', False), ('n(O)→pi*', False),
]:
    check(f'RYD_PAT({text!r})', bool(RYD_PAT.search(text)), want)

# --- klass ------------------------------------------------------------------
check("klass('sco','dou','')", klass('sco', 'dou', ''), 'TM')       # TM wins over Double
check("klass('ScO','dou','')", klass('ScO', 'dou', ''), 'TM')       # case-insensitive
check("klass('furan','dou','V')", klass('furan', 'dou', 'V'), 'Double')
check("klass('furan','p3s','R')", klass('furan', 'p3s', 'R'), 'Rydberg')
check("klass('furan','ppi','V')", klass('furan', 'ppi', 'V'), 'Single')

# --- the generated files ----------------------------------------------------
for arm in ARMS:
    rows = list(csv.DictReader(open(os.path.join(ROOT, f'audit_{arm}.csv'))))
    # every arm is scored against the whole master reference, never a replica
    scope = sum(1 for r in rows if r['record_type'] in ('PAIRED', 'REF_UNMATCHED'))
    check(f'{arm}: all master reference states accounted for', scope, n_master)

    scored = list(csv.DictReader(open(os.path.join(ROOT, f'scored_{arm}.csv'))))
    want_paired = sum(1 for r in scored if not r['pairing'].startswith('NOT_MATCHED'))
    check(f'{arm}: PAIRED count matches scored file',
          sum(1 for r in rows if r['record_type'] == 'PAIRED'), want_paired)

    # every PAIRED row carries both sides; no other row carries both
    for r in rows:
        both = bool(r['ref_mol_id']) and bool(r['arm_mol_id'])
        if (r['record_type'] == 'PAIRED') != both:
            fails.append(f'{arm}: {r["record_type"]} row with both={both}: '
                         f'{r["ref_mol_id"]}/{r["arm_mol_id"]}')
            break

    # no reference state used twice
    seen = set()
    for r in rows:
        if r['record_type'] == 'PAIRED':
            k = (r['ref_mol_id'], r['ref_state_label'])
            if k in seen: fails.append(f'{arm}: reference state paired twice: {k}')
            seen.add(k)

def find(arm, **kw):
    for r in csv.DictReader(open(os.path.join(ROOT, f'audit_{arm}.csv'))):
        if all(r[k] == v for k, v in kw.items()): return r
    return None

# known-WRONG pairing: a computed triplet scored against a singlet reference
r = find('decision', molecule='naphthalene', record_type='PAIRED')
check('decision/naphthalene is the known-wrong case', (r or {}).get('arm_state_label'), 'T1 (pi -> pi*)')
check('  ... flagged spin_mismatch', (r or {}).get('flag_spin_mismatch'), 'TRUE')
check('  ... arm mult derived', (r or {}).get('arm_mult_derived'), '3')
check('  ... ref mult', (r or {}).get('ref_mult'), '1')
check('  ... flagged large negative', (r or {}).get('flag_large_negative_residual'), 'TRUE')

# known-CORRECT pairing: singlet n->pi* against singlet n->pi*
r = find('decision', molecule='acetaldehyde', record_type='PAIRED', arm_state_label='S1 (n -> pi*)')
check('decision/acetaldehyde S1 is the known-good case', (r or {}).get('ref_state_label'), "1A''(n->pi*)")
check('  ... not flagged', (r or {}).get('flag_spin_mismatch'), 'FALSE')
check('  ... ref mult', (r or {}).get('ref_mult'), '1')

# a reference the scored file omits entirely must still appear
r = find('decision', record_type='REF_UNMATCHED', pairing_rule='ABSENT FROM scored_decision.csv')
check('decision: omitted references are recovered', r is not None, True)

# a computed state never used in a pairing must still appear
r = find('decision', record_type='COMPUTED_UNPAIRED')
check('decision: unpaired computed states are recovered', r is not None, True)

print('\n'.join(f'FAIL  {f}' for f in fails) if fails else 'all checks passed')
sys.exit(1 if fails else 0)
