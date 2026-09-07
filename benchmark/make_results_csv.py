"""Per-arm results file extracted from the ORCA outputs in runs/.

Writes results_<arm>.csv: one row per computed state, read from every
runs/<mol_id>/attempt_NN/<mol_id>.out the arm produced, in the master
reference's own column format so an arm file and the reference can be read,
joined or diffed side by side.

    reference                       arm results file
    ------------------------------  ----------------------------------------
    mol_id                          mol_id
    molecule                        molecule
    spec                            spec
    geometry                        geometry
    point_group_labels              point_group_labels
    mult                            mult
    active_space                    active_space          (REALISED, read back)
    state_average                   state_average
    state_label                     state_label           (run-local)
    published_sc_nevpt2_eV          computed_sc_nevpt2_eV
    published_sa_casscf_eV          computed_sa_casscf_eV

The source is the output, never the request:

  active_space   "Number of active electrons/orbitals" as ORCA reports them
                 after building the space, with the requested nel/norb from
                 the .inp kept alongside in requested_active_space. Where AVAS
                 built the space the requested pair is a placeholder it
                 overwrote, so the two columns differ and both are worth
                 having (CLAUDE.md readback 3).
  point_group    the reduced point group ORCA actually used, not the one
                 asked for; "C1 (UseSym off)" when no symmetry block ran.
  state_label    run-local by construction: "mult M [irrep X] root N". An MO
                 index or a root position means something only inside the run
                 that printed it (readback 4), so no label is carried between
                 runs here.

CASSCF and NEVPT2 excitation energies are kept in separate columns, from
their own transition tables, and are never mixed (CLAUDE.md: compare CASSCF
against CASSCF).

Every attempt is emitted, not just the accepted one, with is_accepted_attempt
marking the attempt state.json actually converged on - a rule-E revert leaves
the LAST attempt a rejected trial, so "latest" and "accepted" differ.

banked_state_label joins each extracted state back to the arm's own
logs/results.csv row by matching molecule and NEVPT2 energy to 1 meV. That is
a verification, not a lookup: banked_match reports EXACT, AMBIGUOUS (several
banked rows within tolerance) or NONE.
"""
import csv, json, os, re, sys, collections
from pathlib import Path

ROOT = Path(__file__).resolve().parent
REPO = ROOT.parent
sys.path.insert(0, str(REPO / 'code'))
from casscf_agent.parsing import parse_orca_output          # noqa: E402

ARMS = {
    'decision':    dict(runs='decision/runs',    banked='decision/logs/results.csv',
                     label='state_label'),
    'baseline': dict(runs='baseline/runs', banked='baseline/logs/results.csv',
                     label='state_label'),
}

BANKED_TOL_EV = 0.001

FIELDS = [
    # --- mirrors the master reference, name for name ---
    'mol_id', 'molecule', 'spec', 'geometry', 'point_group_labels', 'mult',
    'active_space', 'state_average', 'state_label',
    'computed_sc_nevpt2_eV', 'computed_sa_casscf_eV',
    # --- what produced this state ---
    'irrep', 'root', 'block', 'attempt', 'is_accepted_attempt',
    'requested_active_space', 'requested_state_average', 'basis', 'charge',
    'casscf_converged', 'scf_converged', 'terminated_normally', 'error_message',
    'n_active_orbitals', 'noons', 'out_file', 'accepted_attempt_source',
    # --- join back to the arm's own banked row ---
    'banked_state_label', 'banked_ci_character', 'banked_eV', 'banked_match',
]

ACTIVE_EL_RE   = re.compile(r'Number of active electrons\s*\.\.\.\s*(\d+)')
ACTIVE_ORB_RE  = re.compile(r'Number of active orbitals\s*\.\.\.\s*(\d+)')
BLOCK_RE       = re.compile(
    r'CAS-SCF STATES FOR BLOCK\s+(\d+)\s+MULT=\s*(\d+)\s*(?:IRREP=\s*(\S+)\s*)?NROOTS=\s*(\d+)')
REDUCED_PG_RE  = re.compile(r'Reduced point group\s*\.\.\.\.\s*(\S+)')
AUTO_PG_RE     = re.compile(r'Auto-detected point group\s*\.\.\.\.\s*(\S+)')
INP_NEL_RE     = re.compile(r'^\s*nel\s+(\d+)', re.I | re.M)
INP_NORB_RE    = re.compile(r'^\s*norb\s+(\d+)', re.I | re.M)
INP_NROOTS_RE  = re.compile(r'^\s*nroots\s+([\d,\s]+)', re.I | re.M)
INP_BASIS_RE   = re.compile(r'^!\s*(\S+)', re.M)
XYZFILE_RE     = re.compile(r'\*\s*xyzfile\s+(-?\d+)\s+(\d+)\s+(\S+)', re.I)

def molecule_of(mol_id):
    return re.sub(r'__s\d+$', '', mol_id)

def spec_of(mol_id):
    m = re.search(r'__(s\d+)$', mol_id)
    return m.group(1) if m else ''

def read_inp(inp_path):
    """Requested space/roots and the charge+geometry the job actually used."""
    d = {}
    if not inp_path.exists():
        return d
    t = inp_path.read_text(errors='replace')
    nel, norb = INP_NEL_RE.search(t), INP_NORB_RE.search(t)
    if nel and norb:
        d['requested_active_space'] = f'{nel.group(1)},{norb.group(1)}'
    m = INP_NROOTS_RE.search(t)
    if m: d['requested_state_average'] = re.sub(r'\s+', '', m.group(1)).rstrip(',')
    m = INP_BASIS_RE.search(t)
    if m: d['basis'] = m.group(1)
    m = XYZFILE_RE.search(t)
    if m:
        d['charge'] = m.group(1)
        d['xyz'] = m.group(3)
    return d

def accepted_attempt(state, converged=None):
    """(attempt, how) - the attempt state.json converged on, not the last one.

    The gbw pointers are the authority, but 49 of decision's runs and 12 of
    energies' carry status 'converged' with all three pointers set to None.
    Excluding those runs silently dropped 17 reference molecules from decision
    (naphthalene among them) even though converged outputs were on disk, so
    there are fallbacks - and `how` records which rule fired, because a
    fallback is a judgement about someone else's run and must be auditable
    rather than indistinguishable from a recorded pointer.

    `converged` maps attempt number -> did that attempt's CASSCF converge.
    """
    for key in ('best_converged_gbw', 'last_converged_gbw', 'last_gbw'):
        p = state.get(key)
        if p:
            m = re.search(r'attempt_(\d+)', str(p))
            if m:
                return m.group(1), f'state.json:{key}'
    if not converged:
        return None, 'none'
    # the attempt counter, but only if that attempt actually converged - a
    # rule-E revert can leave the counter pointing at a rejected trial
    n = state.get('attempt')
    if n is not None:
        key = f'{int(n):02d}'
        if converged.get(key):
            return key, 'state.json:attempt (no gbw pointer)'
    ok = sorted(k for k, v in converged.items() if v)
    if ok:
        return ok[-1], 'highest converged attempt (no gbw pointer)'
    return None, 'none'

def build(arm, cfg):
    runs_dir = REPO / cfg['runs']
    banked_rows = list(csv.DictReader(open(REPO / cfg['banked'])))
    lk = cfg['label']
    banked_by_mol = collections.defaultdict(list)
    for b in banked_rows:
        try:
            banked_by_mol[b['mol_id']].append((float(b['computed_eV']), b))
        except (ValueError, KeyError):
            pass

    out = []
    for run in sorted(p for p in runs_dir.iterdir() if p.is_dir()):
        mol_id = run.name
        state = {}
        sp = run / 'state.json'
        if sp.exists():
            try: state = json.load(open(sp))
            except Exception: state = {}
        parsed = []
        for att in sorted(run.glob('attempt_*')):
            if not att.is_dir(): continue
            outs = sorted(att.glob('*.out'))
            if not outs: continue
            try:
                parsed.append((att, outs[0], parse_orca_output(outs[0])))
            except Exception as exc:
                print(f'  ! parse failed {outs[0]}: {exc}', file=sys.stderr)
        converged = {re.search(r'attempt_(\d+)', a.name).group(1): bool(r.casscf_converged)
                     for a, _, r in parsed}
        accepted, accepted_how = accepted_attempt(state, converged)

        for att, out_path, r in parsed:
            text = r.raw_text
            inp = read_inp(att / f'{mol_id}.inp')
            att_no = re.search(r'attempt_(\d+)', att.name).group(1)

            nel = ACTIVE_EL_RE.search(text)
            norb = ACTIVE_ORB_RE.search(text)
            realised = f'{nel.group(1)},{norb.group(1)}' if nel and norb else ''

            blocks = BLOCK_RE.findall(text)
            seen, nroots_by_block, irrep_by_block = set(), [], {}
            for bno, bmult, birrep, bnroots in blocks:
                key = (bno, bmult, birrep)
                if key in seen: continue
                seen.add(key)
                nroots_by_block.append(bnroots)
                irrep_by_block[(int(bmult), (birrep or None))] = birrep or ''
            state_average = ','.join(nroots_by_block)

            pg = REDUCED_PG_RE.search(text) or AUTO_PG_RE.search(text)
            pg_label = pg.group(1) if pg else 'C1 (UseSym off)'

            geom = ''
            if inp.get('xyz'):
                geom = os.path.relpath(att / inp['xyz'], REPO)

            keys = set(r.roots_by_block) | set(r.nevpt2_roots_by_block)
            for (mult, irrep, root) in sorted(keys, key=lambda k: (k[0], str(k[1]), k[2])):
                cas = r.roots_by_block.get((mult, irrep, root))
                pt2 = r.nevpt2_roots_by_block.get((mult, irrep, root))
                lbl = f'mult {mult}' + (f' irrep {irrep}' if irrep else '') + f' root {root}'

                bl = bc = be = ''
                match = 'NONE'
                if pt2 is not None:
                    near = [(v, b) for v, b in banked_by_mol.get(mol_id, [])
                            if abs(v - pt2) <= BANKED_TOL_EV]
                    if len(near) == 1:
                        match = 'EXACT'; bl = near[0][1][lk]
                        bc = near[0][1].get('ci_character', ''); be = f'{near[0][0]:.3f}'
                    elif len(near) > 1:
                        match = 'AMBIGUOUS'
                        bl = ' | '.join(sorted({b[lk] for _, b in near}))
                        be = f'{near[0][0]:.3f}'

                row = dict.fromkeys(FIELDS, '')
                row.update(
                    mol_id=mol_id, molecule=molecule_of(mol_id), spec=spec_of(mol_id),
                    geometry=geom, point_group_labels=pg_label, mult=mult,
                    active_space=realised, state_average=state_average,
                    state_label=lbl,
                    computed_sc_nevpt2_eV=('' if pt2 is None else f'{pt2:.4f}'),
                    computed_sa_casscf_eV=('' if cas is None else f'{cas:.4f}'),
                    irrep=(irrep or ''), root=root,
                    block=irrep_by_block.get((mult, irrep), ''),
                    attempt=att_no,
                    is_accepted_attempt=str(att_no == accepted).upper(),
                    accepted_attempt_source=(accepted_how if att_no == accepted else ''),
                    requested_active_space=inp.get('requested_active_space', ''),
                    requested_state_average=inp.get('requested_state_average', ''),
                    basis=inp.get('basis', ''), charge=inp.get('charge', ''),
                    casscf_converged=('' if r.casscf_converged is None
                                      else str(r.casscf_converged).upper()),
                    scf_converged=('' if r.scf_converged is None
                                   else str(r.scf_converged).upper()),
                    terminated_normally=str(not r.error_termination).upper(),
                    error_message=(r.error_message or ''),
                    n_active_orbitals=len(r.noons),
                    noons=' '.join(f'{n:.4f}' for n in r.noons),
                    out_file=os.path.relpath(out_path, REPO),
                    banked_state_label=bl, banked_ci_character=bc,
                    banked_eV=be, banked_match=match)
                out.append(row)

    out.sort(key=lambda x: (x['molecule'].lower(), x['mol_id'], int(x['attempt']),
                            int(x['mult']), str(x['irrep']), int(x['root'])))
    path = ROOT / f'results_{arm}.csv'
    with open(path, 'w', newline='') as fh:
        w = csv.DictWriter(fh, fieldnames=FIELDS)
        w.writeheader(); w.writerows(out)
    return path, out

if __name__ == '__main__':
    for arm, cfg in ARMS.items():
        path, out = build(arm, cfg)
        acc = [r for r in out if r['is_accepted_attempt'] == 'TRUE']
        bm = collections.Counter(r['banked_match'] for r in acc)
        print(f'{path.name}: {len(out)} states from '
              f'{len({r["out_file"] for r in out})} outputs, '
              f'{len({r["mol_id"] for r in out})} runs')
        print(f'    accepted-attempt states: {len(acc)}   '
              f'with NEVPT2: {sum(1 for r in acc if r["computed_sc_nevpt2_eV"])}   '
              f'with CASSCF: {sum(1 for r in acc if r["computed_sa_casscf_eV"])}')
        print(f'    realised != requested space: '
              f'{sum(1 for r in acc if r["requested_active_space"] and r["active_space"] and r["active_space"] != r["requested_active_space"])}')
        print('    banked join (accepted attempts): ' +
              '  '.join(f'{k}={v}' for k, v in bm.most_common()))
