from __future__ import annotations
import hashlib
import json
import subprocess
import sys
import tempfile
from pathlib import Path
from g3_mechanism_variation import W, CAUSES, CONTROLS

ROOT = Path(__file__).resolve().parent
RUN = ROOT / 'results' / 'g3_position_variation'
OPS = ('begin', 'left', 'right', 'merge', 'commit', 'inspect', 'close')

def make_case(split, number, inspections, side_repeats):
    shift = (number * 2 + (0 if split == 'calibration' else 1)) % 7
    bindings = {f'p{j}': OPS[(j + shift) % 7] for j in range(7)}
    inverse = {v: k for k, v in bindings.items()}
    side = 'left' if number % 2 == 0 else 'right'
    sequence = [inverse['begin']] + [inverse[side]] * side_repeats + [inverse['merge']]
    sequence += [inverse['inspect']] * inspections
    sequence += [inverse['commit'], inverse['close']]
    return {'id': f'G3_POS_{split[:3].upper()}_{number:02d}', 'bindings': bindings, 'expected_path': [side], 'sequence': sequence}

def action_list(case, control):
    sequence = list(case['sequence']); inverse = {v: k for k, v in case['bindings'].items()}
    side = inverse[case['expected_path'][0]]
    if control == 'growth_disabled': sequence.remove(side)
    elif control == 'updater_disabled': sequence.remove(inverse['commit'])
    elif control == 'random_memory_matched': sequence[sequence.index(side)] = inverse['right' if side == inverse['left'] else 'left']
    return sequence

def execute(case, cause, variant, control, root, token):
    workflow = W(root, case, cause, variant, control, token)
    return {'outputs': [workflow.step(a) for a in action_list(case, control)], 'artifact': workflow.persisted()}

def main():
    calibration = [(make_case('calibration', i, 2 + i % 2, 2 + i % 2), CAUSES[i]) for i in range(3)]
    heldout = [(make_case('heldout', i, 4 + i % 2, 3 + i % 2), CAUSES[i % 3]) for i in range(9)]
    public, private = [], []
    with tempfile.TemporaryDirectory(prefix='kairo_g3_pos_') as temp:
        for split, items in (('calibration', calibration), ('heldout', heldout)):
            for case, cause in items:
                token = f'pv_{len(public):02d}'
                variant = 'calibration' if split == 'calibration' else 'heldout'
                base = execute(case, 'none', variant, 'competent_replay_reacquisition', Path(temp) / f'{case["id"]}_base', token)
                rows = {control: execute(case, cause, variant, control, Path(temp) / f'{case["id"]}_{control}', token) for control in CONTROLS}
                public.append({'split': split, 'case': case['id'], 'baseline': base, 'rows': rows})
                private.append({'case': case['id'], 'cause': cause})
    RUN.mkdir(parents=True, exist_ok=True)
    (RUN / 'PUBLIC_METRICS.json').write_text(json.dumps({'schema': 'kairo.g3.position_variation.public.v1', 'rows': public}, indent=2) + '\n')
    (RUN / 'CALIBRATION_LABELS.json').write_text(json.dumps({case['id']: cause for case, cause in calibration}, indent=2) + '\n')
    (RUN / 'CAUSE_KEY.private.json').write_text(json.dumps(private, indent=2) + '\n')
    subprocess.run([sys.executable, str(ROOT / 'g3_position_variation_learner.py')], check=True)
    subprocess.run([sys.executable, str(ROOT / 'g3_position_variation_audit.py')], check=True)
    print(json.dumps({'targets': len(heldout), 'source_sha256': hashlib.sha256(Path(__file__).read_bytes()).hexdigest(), 'promotion_eligible': False}, sort_keys=True))

if __name__ == '__main__': main()
