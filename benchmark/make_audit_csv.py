"""SUPERSEDED - do not run this as part of the pipeline.

score_arms.py is the current scorer and writes audit_<arm>.csv itself (with
a different, incompatible schema - it pairs on multiplicity as a hard gate,
which this script's pairing does not; see score_arms.py's own docstring:
"The previous pairing did not use it ... that is the defect this scorer
exists to not repeat", referring to this script). Running make_audit_csv.py
after score_arms.py silently overwrites the current audit_<arm>.csv with the
older, weaker pairing; running it before just gets overwritten in turn.
__pycache__ timestamps from the original run confirm this ran first
(10:05), before make_results_csv.py (10:35) and score_arms.py (10:48, then
12:14 final) - i.e. this was the earlier draft, not the current pipeline.

test_audit_csv.py's own "generated files" section already fails against the
audit_<arm>.csv files on disk today (KeyError: 'ref_mol_id') because that
file now has score_arms.py's schema, not this script's - confirming the
mismatch rather than a regression. Kept for reference / in case its
independent (banked-vs-reference, bypassing the raw .out re-parse) angle is
ever wanted again, but rename its output before running it, and update its
pairing to gate on multiplicity first if reviving it. See BENCHMARK.md.

Per-arm audit CSV: full outer join of reference states and computed states.

One row per audit slot:
  PAIRED            - a computed state matched to a reference state
  REF_UNMATCHED     - a reference state with no computed counterpart
                      (includes references the scored file omits entirely,
                      which are invisible in scored_<arm>.csv)
  COMPUTED_UNPAIRED - a computed state never used in any pairing (also
                      invisible in scored_<arm>.csv)

Every arm is scored against the whole master reference,
questdb_sc_nevpt2_reference.csv - all 551 states, never a per-arm replica.
A molecule an arm never attempted therefore costs it coverage rather than
disappearing from its denominator; flag_arm_never_attempted_molecule
separates that case from "attempted, but this state was not matched".

Audit flags are derived here, not taken from the scored files.
"""
import csv, os, re, collections

ROOT = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(ROOT)
TM_MOLS = {'cucl', 'scf', 'sco', 'scs', 'zno', 'zns'}
LARGE_NEGATIVE_EV = -1.0

ARMS = {
    'decision':    dict(results='decision/logs/results.csv',    label='state_label'),
    'baseline': dict(results='baseline/logs/results.csv', label='state_label'),
}

def molecule_of(mol_id):
    return re.sub(r'__s\d+$', '', mol_id)

def klass(mol, typ, vr):
    if mol.lower() in TM_MOLS: return 'TM'
    if typ.strip() == 'dou': return 'Double'
    if vr.strip() == 'R': return 'Rydberg'
    return 'Single'

def derive_mult(label, ci_character=''):
    """Multiplicity implied by the arm's own state label; None if not stated."""
    s = f'{label} {ci_character}'
    m = re.search(r'mult\s*([0-9])', s)
    if m: return m.group(1)
    m = re.match(r'([STDQ])[\s0-9(]', label.strip() + ' ')
    if m: return {'S': '1', 'T': '3', 'D': '2', 'Q': '4'}[m.group(1)]
    for word, mult in [('triplet','3'), ('singlet','1'), ('quartet','4'),
                       ('doublet','2'), ('quintet','5'), ('sextet','6')]:
        if re.search(rf'\b{word}\b', s, re.I): return mult
    return None

VAGUE = {'valence', 'triplet', 'singlet', 'dropped_computed', 'mixed', ''}
# Rydberg shell: lowercase 3s/3p/3d/4s... optionally with an x/y/z component.
# Case-sensitive on the shell letter so '4Sigma' and '3Delta' do not match it;
# the word alternatives stay case-insensitive so 'RYDBERG' does.
RYD_PAT = re.compile(r'(?i:rydberg|diffuse)|(?<![A-Za-z])[34][spd](?:[xyz]\d*)?(?![A-Za-z])')

FIELDS = [
    'arm', 'molecule', 'record_type',
    'ref_mol_id', 'ref_state_label', 'ref_mult', 'ref_class', 'ref_type', 'ref_V_R',
    'ref_sc_nevpt2_eV', 'ref_sa_casscf_eV', 'ref_quest_state', 'ref_pct_T1_CC3', 'ref_f_osc',
    'arm_mol_id', 'arm_spec', 'arm_state_label', 'arm_ci_character',
    'arm_mult_stated', 'arm_mult_derived', 'arm_method', 'arm_computed_eV',
    'arm_grounding_type', 'arm_grounded_in', 'arm_outcome',
    'residual_eV', 'abs_residual_eV', 'pairing_rule',
    'flag_spin_mismatch', 'flag_spin_unknown', 'flag_large_negative_residual',
    'flag_vague_arm_label', 'flag_ryd_ref_valence_arm', 'flag_molecule_not_in_reference',
    'flag_arm_never_attempted_molecule',
]

def blank():
    return dict.fromkeys(FIELDS, '')

def build(arm, cfg):
    master = list(csv.DictReader(open(os.path.join(ROOT, 'questdb_sc_nevpt2_reference.csv'))))
    arm_rows = list(csv.DictReader(open(os.path.join(REPO, cfg['results']))))
    scored = list(csv.DictReader(open(os.path.join(ROOT, f'scored_{arm}.csv'))))
    lk = cfg['label']

    arm_mols = {molecule_of(r['mol_id']).lower() for r in arm_rows}
    ref_mols = {r['molecule'].lower() for r in master}
    ref_by_key = {(r['mol_id'], r['state_label']): r for r in master}
    arm_by_key = {(r['mol_id'], r[lk]): r for r in arm_rows}

    out, used_refs, used_arm = [], set(), set()

    for s in scored:
        is_pair = not s['pairing'].startswith('NOT_MATCHED')
        ref = ref_by_key.get((s['benchmark_mol_id'], s['benchmark_state_label']), {})
        row = blank()
        row.update(arm=arm, molecule=s['molecule'],
                   record_type='PAIRED' if is_pair else 'REF_UNMATCHED',
                   ref_mol_id=s['benchmark_mol_id'], ref_state_label=s['benchmark_state_label'],
                   ref_mult=ref.get('mult', ''),
                   ref_class=s['state_class'] or klass(s['molecule'], ref.get('type',''), ref.get('V_R','')),
                   ref_type=s['benchmark_type'], ref_V_R=s['V_R'],
                   ref_sc_nevpt2_eV=s['benchmark_sc_nevpt2_eV'],
                   ref_sa_casscf_eV=ref.get('published_sa_casscf_eV', ''),
                   ref_quest_state=ref.get('quest_state', ''),
                   ref_pct_T1_CC3=ref.get('pct_T1_CC3', ''), ref_f_osc=ref.get('f_osc', ''),
                   pairing_rule=s['pairing'])
        used_refs.add((s['benchmark_mol_id'], s['benchmark_state_label']))
        if is_pair:
            a = arm_by_key.get((s['arm_mol_id'], s['arm_state_label']), {})
            used_arm.add((s['arm_mol_id'], s['arm_state_label']))
            ci = a.get('ci_character', '') or s['arm_derived_character']
            dm = derive_mult(s['arm_state_label'], ci)
            rm = ref.get('mult', '')
            res = s['residual_eV']
            row.update(arm_mol_id=s['arm_mol_id'], arm_spec=a.get('spec', ''),
                       arm_state_label=s['arm_state_label'], arm_ci_character=ci,
                       arm_mult_stated=a.get('mult', ''), arm_mult_derived=dm or '',
                       arm_method=a.get('method', ''), arm_computed_eV=s['arm_sc_nevpt2_eV'],
                       arm_grounding_type=a.get('grounding_type', ''),
                       arm_grounded_in=a.get('grounded_in', ''), arm_outcome=a.get('outcome', ''),
                       residual_eV=res,
                       abs_residual_eV=f'{abs(float(res)):.4f}' if res else '',
                       flag_spin_mismatch=str(bool(dm and rm and dm != rm)).upper(),
                       flag_spin_unknown=str(not (dm and rm)).upper(),
                       flag_large_negative_residual=str(bool(res and float(res) < LARGE_NEGATIVE_EV)).upper(),
                       flag_vague_arm_label=str(s['arm_state_label'].strip().lower() in VAGUE).upper(),
                       flag_ryd_ref_valence_arm=str(bool(
                           s['V_R'] == 'R' and not RYD_PAT.search(s['arm_state_label'] + ci))).upper())
        out.append(row)

    for r in master:                                  # references the scored file never lists
        if (r['mol_id'], r['state_label']) in used_refs: continue
        row = blank()
        row.update(arm=arm, molecule=r['molecule'], record_type='REF_UNMATCHED',
                   ref_mol_id=r['mol_id'], ref_state_label=r['state_label'], ref_mult=r['mult'],
                   ref_class=klass(r['molecule'], r['type'], r['V_R']),
                   ref_type=r['type'], ref_V_R=r['V_R'],
                   ref_sc_nevpt2_eV=r['published_sc_nevpt2_eV'],
                   ref_sa_casscf_eV=r['published_sa_casscf_eV'], ref_quest_state=r['quest_state'],
                   ref_pct_T1_CC3=r['pct_T1_CC3'], ref_f_osc=r['f_osc'],
                   pairing_rule=f'ABSENT FROM scored_{arm}.csv',
                   flag_arm_never_attempted_molecule=str(
                       r['molecule'].lower() not in arm_mols).upper())
        out.append(row)

    for a in arm_rows:                                # computed states never used in a pairing
        if (a['mol_id'], a[lk]) in used_arm: continue
        mol = molecule_of(a['mol_id'])
        ci = a.get('ci_character', '')
        dm = derive_mult(a[lk], ci)
        row = blank()
        row.update(arm=arm, molecule=mol, record_type='COMPUTED_UNPAIRED',
                   arm_mol_id=a['mol_id'], arm_spec=a.get('spec', ''), arm_state_label=a[lk],
                   arm_ci_character=ci, arm_mult_stated=a.get('mult', ''),
                   arm_mult_derived=dm or '', arm_method=a.get('method', ''),
                   arm_computed_eV=a.get('computed_eV', ''),
                   arm_grounding_type=a.get('grounding_type', ''),
                   arm_grounded_in=a.get('grounded_in', ''), arm_outcome=a.get('outcome', ''),
                   flag_spin_unknown=str(dm is None).upper(),
                   flag_vague_arm_label=str(a[lk].strip().lower() in VAGUE).upper(),
                   flag_molecule_not_in_reference=str(mol.lower() not in ref_mols).upper())
        out.append(row)

    order = {'PAIRED': 0, 'REF_UNMATCHED': 1, 'COMPUTED_UNPAIRED': 2}
    out.sort(key=lambda r: (r['molecule'].lower(), order[r['record_type']],
                            r['ref_class'], r['ref_sc_nevpt2_eV'], r['arm_state_label']))
    path = os.path.join(ROOT, f'audit_{arm}.csv')
    with open(path, 'w', newline='') as fh:
        w = csv.DictWriter(fh, fieldnames=FIELDS)
        w.writeheader(); w.writerows(out)
    return path, out, len(master)

if __name__ == '__main__':
    for arm, cfg in ARMS.items():
        path, out, nscope = build(arm, cfg)
        c = collections.Counter(r['record_type'] for r in out)
        f = collections.Counter(k for r in out for k in FIELDS
                                if k.startswith('flag_') and r[k] == 'TRUE')
        print(f'{os.path.basename(path)}: {len(out)} rows   master reference={nscope} states')
        print('    ' + '  '.join(f'{k}={v}' for k, v in sorted(c.items())))
        print('    ' + '  '.join(f'{k[5:]}={v}' for k, v in sorted(f.items())))
