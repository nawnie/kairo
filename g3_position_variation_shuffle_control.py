import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent
RUN = ROOT / 'results' / 'g3_position_variation'
data = json.loads((RUN / 'PUBLIC_METRICS.json').read_text())
private = {x['case']: x['cause'] for x in json.loads((RUN / 'CAUSE_KEY.private.json').read_text())}
calibration = [x for x in data['rows'] if x['split'] == 'calibration']
heldout = [x for x in data['rows'] if x['split'] == 'heldout']
labels = [private[x['case']] for x in calibration]
shuffled = labels[1:] + labels[:1]
def feature(x):
    b = x['baseline']['outputs']; r = x['rows']['competent_replay_reacquisition']['outputs']
    return (int(any(a != z for a, z in zip(b, r))), int(x['baseline']['artifact'] != x['rows']['competent_replay_reacquisition']['artifact']))
prototypes = {label: feature(item) for item, label in zip(calibration, shuffled)}
rows = []
for item in heldout:
    matches = [label for label, value in prototypes.items() if value == feature(item)]
    diagnosis = matches[0] if len(matches) == 1 else 'unknown'
    rows.append({'case': item['case'], 'diagnosis': diagnosis, 'expected': private[item['case']], 'match': diagnosis == private[item['case']]})
out = {'schema': 'kairo.g3.position_variation.shuffle_control.v1', 'heldout_cases': len(rows), 'matches': sum(x['match'] for x in rows), 'accuracy': sum(x['match'] for x in rows) / len(rows), 'rows': rows, 'label_permutation': 'left_rotation_of_calibration_labels', 'promotion_eligible': False}
(ROOT / 'verification' / 'AUDIT_G3_POSITION_VARIATION_SHUFFLE.json').write_text(json.dumps(out, indent=2) + '\n')
print(json.dumps({'heldout_cases': len(rows), 'matches': out['matches'], 'accuracy': out['accuracy'], 'promotion_eligible': False}, sort_keys=True))
