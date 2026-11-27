"""Freeze source trace selection, grammar, controls and new targets."""
import json
from pathlib import Path
from kairo_r11.benchmark import write
from kairo_r12.benchmark import sha
from .environment import expand


def main():
    root = Path.cwd(); out = root / 'datasets/r19'; out.mkdir(exist_ok=False)
    donors = []; sources = {}; acquisitions = []
    initial = json.loads((root/'results/r15/initial/LEARNING.json').read_text())
    sources['results/r15/initial/LEARNING.json'] = sha(root/'results/r15/initial/LEARNING.json')
    for n in (3, 5, 9):
        path = f'results/r18/threshold_{n}/feedback/RESULT.json'
        result = json.loads((root/path).read_text()); sources[path] = sha(root/path)
        ep = next(e for e in result['episodes'] if e['task'] == 'task_04')
        donors.append({'source': path, 'source_sha256': sources[path], 'task': ep['task'],
            'status': ep['status'], 'plans': [p['actions'] for p in ep['plans']],
            'actions': ep['actions']})
        costs = [{'queries': e['learning']['queries'], 'input_symbols': e['learning']['input_symbols']}
                 for e in result['epochs']]
        acquisitions.extend(costs)
        if n == 9:
            retained = next(e['learning'] for e in result['epochs'] if e['task'] == 'task_04')
            reference_costs = costs
    write(out/'DONORS.json', donors); write(out/'INITIAL_LEARNING.json', retained)
    def total(rows):
        return {key: initial[key] + sum(row[key] for row in rows) for key in ('queries','input_symbols')}
    write(out/'HISTORICAL_COSTS.json', {'macro': total(acquisitions), 'model_feedback': total(reference_costs),
        'initial': {k: initial[k] for k in ('queries','input_symbols')},
        'macro_acquisitions': acquisitions, 'reference_acquisitions': reference_costs})
    worlds = [{'id': f'consecutive_{n}', 'kind': 'consecutive', 'threshold': n, 'model': expand('consecutive', n)}
              for n in (2,4,6,8,12,17)]
    base = json.loads((root/'datasets/r15/private_worlds.json').read_text())[0]['model']
    worlds += [{'id':'always_open','kind':'open','model':base},
               {'id':'cumulative_6','kind':'cumulative','model':expand('cumulative')},
               {'id':'window_7','kind':'window','model':expand('window')}]
    write(out/'private_worlds.json', worlds)
    write(out/'GOAL.json', {'label':'twelve_inspections_then_no_key_delivery',
        'require':['room:workshop']*12 + ['parcel_collected','delivered'], 'forbid':['key_collected']})
    protocol = json.loads((root/'datasets/r18/PROTOCOL.json').read_text())
    protocol['macro'] = {'query_budget':48,'symbol_budget':2048,'word_limit':40,'profile_limit':32}
    protocol['policies'] = ['adaptive_macro','sweep_macro','model_feedback']
    write(out/'PROTOCOL.json', protocol)
    write(out/'FREEZE.json', {'files': {p.name:sha(p) for p in sorted(out.glob('*.json'))},
        'source_files':sources,'protocol_sha256':sha(root/'R19_PROTOCOL.md'),
        'environment_sha256':sha(root/'kairo_r19/environment.py'),
        'frozen_before_r19_policy_implementation_and_evaluation':True})
    print(json.dumps({'cases':len(worlds),'states':[len(w['model']['transitions']) for w in worlds]}))


if __name__ == '__main__': main()
