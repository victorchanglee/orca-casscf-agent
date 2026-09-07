"""Known-pass / known-fail cases for make_results_csv.py.

CLAUDE.md: never trust a fresh scoring/comparison script without running it
against at least one known-correct and one known-wrong case first.
The known values below were read out of the ORCA outputs by hand.
"""
import csv, os, re, sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))
from make_results_csv import (molecule_of, spec_of, accepted_attempt,   # noqa: E402
                              BLOCK_RE, ACTIVE_EL_RE, ACTIVE_ORB_RE, ARMS)

fails = []
def check(name, got, want):
    if got != want:
        fails.append(f'{name}: got {got!r}, want {want!r}')

# --- helpers ---------------------------------------------------------------
check("molecule_of('acetaldehyde__s00')", molecule_of('acetaldehyde__s00'), 'acetaldehyde')
check("molecule_of('acetaldehyde')", molecule_of('acetaldehyde'), 'acetaldehyde')
check("spec_of('acetaldehyde__s00')", spec_of('acetaldehyde__s00'), 's00')
check("spec_of('acetaldehyde')", spec_of('acetaldehyde'), '')

# the accepted attempt is the one state.json converged on, NOT the last one
check('accepted_attempt prefers best_converged_gbw',
      accepted_attempt({'best_converged_gbw': '/x/runs/m/attempt_03/m.gbw',
                        'last_gbw': '/x/runs/m/attempt_08/m.gbw'}),
      ('03', 'state.json:best_converged_gbw'))
check('accepted_attempt falls back to last_gbw',
      accepted_attempt({'last_gbw': '/x/runs/m/attempt_08/m.gbw'}),
      ('08', 'state.json:last_gbw'))
check('accepted_attempt with nothing set', accepted_attempt({}), (None, 'none'))

# 49 of decision's runs and 12 of energies' carry status 'converged' with all
# three gbw pointers set to None. Excluding them dropped 17 reference
# molecules from decision, naphthalene among them, despite converged outputs on
# disk - so the fallbacks below exist, and each names the rule it used.
conv = {'01': True, '02': True, '03': False}
check('accepted_attempt falls back to the attempt counter when it converged',
      accepted_attempt({'attempt': 2}, conv),
      ('02', 'state.json:attempt (no gbw pointer)'))
check('accepted_attempt refuses a counter pointing at a FAILED attempt',
      accepted_attempt({'attempt': 3}, conv),
      ('02', 'highest converged attempt (no gbw pointer)'))
check('accepted_attempt with no converged attempt at all',
      accepted_attempt({'attempt': 1}, {'01': False}), (None, 'none'))
check('a gbw pointer still outranks every fallback',
      accepted_attempt({'best_converged_gbw': '/x/attempt_01/m.gbw', 'attempt': 2}, conv),
      ('01', 'state.json:best_converged_gbw'))

# naphthalene is the molecule the bug removed: it must be present, converged
# and marked accepted via a fallback
nap = [x for x in csv.DictReader(open(ROOT / 'results_decision.csv'))
       if x['molecule'] == 'naphthalene' and x['is_accepted_attempt'] == 'TRUE']
check('decision/naphthalene has accepted-attempt states', bool(nap), True)
if nap:
    check('  ... recorded as a fallback, not a pointer',
          'no gbw pointer' in nap[0]['accepted_attempt_source'], True)

# --- block header: with and without an irrep ------------------------------
check('BLOCK_RE without irrep',
      BLOCK_RE.findall('CAS-SCF STATES FOR BLOCK  0 MULT= 3 NROOTS= 4'),
      [('0', '3', '', '4')])
check('BLOCK_RE with irrep',
      BLOCK_RE.findall('CAS-SCF STATES FOR BLOCK  1 MULT= 1 IRREP=B2g NROOTS= 3'),
      [('1', '1', 'B2g', '3')])
check('ACTIVE_EL_RE', ACTIVE_EL_RE.search(
      'Number of active electrons          ...    8').group(1), '8')
check('ACTIVE_ORB_RE', ACTIVE_ORB_RE.search(
      'Number of active orbitals           ...    6').group(1), '6')

# --- the generated files ---------------------------------------------------
def rows(arm):
    return list(csv.DictReader(open(ROOT / f'results_{arm}.csv')))

for arm in ARMS:
    rs = rows(arm)
    check(f'{arm}: file is non-empty', bool(rs), True)

    for r in rs:
        # CASSCF and NEVPT2 live in separate columns and are never mixed.
        # Only a NONZERO dE identical at both levels is the mixing signature:
        # a state degenerate with the ground state sits at exactly 0.0000 in
        # both tables and is legitimate (CH's 2Pi ground pair, roots 0 and 1).
        cas, pt2 = r['computed_sa_casscf_eV'], r['computed_sc_nevpt2_eV']
        if cas and pt2 and cas == pt2 and float(cas) != 0.0:
            fails.append(f'{arm}: CASSCF == NEVPT2 = {cas} on '
                         f'{r["mol_id"]} {r["state_label"]} - levels of theory mixed?')
            break

    # every run's ground state must come out at 0.0 and be the lowest
    by_run = {}
    for r in rs:
        by_run.setdefault((r['mol_id'], r['attempt']), []).append(r)
    for key, group in by_run.items():
        vals = [float(r['computed_sc_nevpt2_eV']) for r in group if r['computed_sc_nevpt2_eV']]
        if vals and min(vals) < -1e-6:
            fails.append(f'{arm}: {key} has a state below its own ground state: {min(vals)}')
            break

    # state_label is run-local by construction
    for r in rs:
        if not re.fullmatch(r'mult \d+( irrep \S+)? root \d+', r['state_label']):
            fails.append(f'{arm}: malformed state_label {r["state_label"]!r}')
            break

    # a symmetry run must carry irrep labels and a real point group
    sym = [r for r in rs if r['irrep']]
    if sym:
        bad = [r for r in sym if r['point_group_labels'] == 'C1 (UseSym off)']
        if bad:
            fails.append(f'{arm}: {len(bad)} rows have an irrep but no point group')

def find(arm, **kw):
    for r in rows(arm):
        if all(r[k] == v for k, v in kw.items()):
            return r
    return None

# --- known-CORRECT: values read by hand from the .out ----------------------
# decision/runs/acetaldehyde__s00/attempt_03 - CAS(8,6), mult 1,3 nroots 4,4, C1
r = find('decision', mol_id='acetaldehyde__s00', attempt='03', mult='3', root='0')
check('decision/acetaldehyde__s00 a03 T0 exists', r is not None, True)
if r:
    check('  ... NEVPT2 dE', r['computed_sc_nevpt2_eV'], '3.8336')
    check('  ... CASSCF dE', r['computed_sa_casscf_eV'], '4.0458')
    check('  ... realised space', r['active_space'], '8,6')
    check('  ... requested space', r['requested_active_space'], '8,6')
    check('  ... state average', r['state_average'], '4,4')
    check('  ... point group', r['point_group_labels'], 'C1 (UseSym off)')
    check('  ... n active orbitals', r['n_active_orbitals'], '6')
    check('  ... converged', r['casscf_converged'], 'TRUE')

r = find('decision', mol_id='acetaldehyde__s00', attempt='03', mult='1', root='0')
check('decision/acetaldehyde__s00 a03 ground is 0.0', (r or {}).get('computed_sc_nevpt2_eV'), '0.0000')

# --- known-CORRECT: a degenerate pair, and the two levels genuinely differ --
# CH is a 2Pi radical: roots 0 and 1 are degenerate at 0.0 in BOTH tables,
# while the 4Sigma pair at roots 1,2 is degenerate within each table and
# different between them - which is what says the two tables were read apart.
r0 = find('decision', mol_id='CH', attempt='01', mult='2', root='0')
r1 = find('decision', mol_id='CH', attempt='01', mult='2', root='1')
check('decision/CH 2Pi ground pair is degenerate at CASSCF',
      (r0 or {}).get('computed_sa_casscf_eV'), (r1 or {}).get('computed_sa_casscf_eV'))
check('decision/CH 2Pi ground pair is degenerate at NEVPT2',
      (r0 or {}).get('computed_sc_nevpt2_eV'), (r1 or {}).get('computed_sc_nevpt2_eV'))
r = find('decision', mol_id='CH', attempt='01', mult='4', root='1')
check('decision/CH 4Sigma CASSCF', (r or {}).get('computed_sa_casscf_eV'), '7.2194')
check('decision/CH 4Sigma NEVPT2', (r or {}).get('computed_sc_nevpt2_eV'), '7.7001')

# --- known-CORRECT: a symmetry run carries its irreps ----------------------
r = find('decision', mol_id='cyanogen_1__s02', attempt='06', irrep='B2g', root='0')
check('decision/cyanogen_1__s02 a06 has irrep-resolved blocks', r is not None, True)
if r:
    check('  ... reduced point group', r['point_group_labels'], 'D2h')
    check('  ... label names the irrep', 'irrep B2g' in r['state_label'], True)

print('\n'.join(f'FAIL  {f}' for f in fails) if fails else 'all checks passed')
sys.exit(1 if fails else 0)
