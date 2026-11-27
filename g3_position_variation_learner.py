import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent
RUN = ROOT / 'results' / 'g3_position_variation'

def feature(item):
    base = item['baseline']['outputs']
    replay = item['rows']['competent_replay_reacquisition']['outputs']
    return (int(any(pair[0] != pair[1] for pair in zip(base, replay))), int(item['baseline']['artifact'] != item['rows']['competent_replay_reacquisition']['artifact']))

data = json.loads((RUN / 'PUBLIC_METRICS.json').read_text())
labels = json.loads((RUN / 'CALIBRATION_LABELS.json').read_text())
prototypes = {labels[x['case']]: feature(x) for x in data['rows'] if x['split'] == 'calibration'}
predictions = []
for item in data['rows']:
    if item['split'] == 'heldout':
        value = feature(item)
        matches = [label for label, prototype in prototypes.items() if prototype == value]
        predictions.append({'case': item['case'], 'diagnosis': matches[0] if len(matches) == 1 else 'unknown', 'feature': value})
(RUN / 'LEARNER_PUBLIC.json').write_text(json.dumps({'schema': 'kairo.g3.position_variation.learner.v1', 'private_key_loaded': False, 'predictions': predictions}, indent=2) + '\n')
print(json.dumps({'predictions': len(predictions), 'private_key_loaded': False}, sort_keys=True))
