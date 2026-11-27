import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent
RUN = ROOT / 'results' / 'g3_position_variation'
PUBLIC_COLLISION = ROOT / 'results' / 'g3_collision_abstention_repair' / 'COLLISION_PUBLIC.json'

def shape(value):
    value = str(value)
    if value.startswith('branch_') or value.startswith('OBS_ALIAS_'): return 'branch_alias'
    if value in ('left_taken', 'right_taken'): return 'branch_taken'
    if value.startswith('V2:'): return 'transformed'
    if value.endswith('_novel'): return 'novel_suffix'
    return value

def feature(item):
    base = item['baseline']['outputs']
    replay = item['rows']['competent_replay_reacquisition']['outputs']
    changes = tuple(sorted(set((shape(a), shape(z)) for a, z in zip(base, replay) if a != z)))
    artifact = int(item['baseline']['artifact'] != item['rows']['competent_replay_reacquisition']['artifact'])
    return (int(bool(changes)), artifact, changes)

data = json.loads((RUN / 'PUBLIC_METRICS.json').read_text())
labels = json.loads((RUN / 'CALIBRATION_LABELS.json').read_text())
prototypes = {labels[x['case']]: feature(x) for x in data['rows'] if x['split'] == 'calibration'}
known = []
for item in data['rows']:
    if item['split'] == 'heldout':
        matches = [label for label, value in prototypes.items() if value == feature(item)]
        known.append({'case': item['case'], 'diagnosis': matches[0] if len(matches) == 1 else 'unknown'})
collision = json.loads(PUBLIC_COLLISION.read_text())
collision_predictions = []
for item in collision:
    matches = [label for label, value in prototypes.items() if value == tuple(item['feature'])]
    collision_predictions.append({'case': item['case'], 'diagnosis': matches[0] if len(matches) == 1 else 'unknown'})
(ROOT / 'results' / 'g3_collision_abstention_repair' / 'LEARNER_PUBLIC_SEPARATED.json').write_text(json.dumps({'schema': 'kairo.g3.collision_abstention_repair.learner.v2', 'private_key_loaded': False, 'known_predictions': known, 'collision_predictions': collision_predictions}, indent=2) + '\n')
print(json.dumps({'known_predictions': len(known), 'collision_predictions': len(collision_predictions), 'private_key_loaded': False}, sort_keys=True))
