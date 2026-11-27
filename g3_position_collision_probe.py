import hashlib
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent
RUN = ROOT / 'results' / 'g3_position_variation'
OUT = ROOT / 'results' / 'g3_position_collision_probe'
public = json.loads((RUN / 'PUBLIC_METRICS.json').read_text())
private = {x['case']: x['cause'] for x in json.loads((RUN / 'CAUSE_KEY.private.json').read_text())}
heldout = [x for x in public['rows'] if x['split'] == 'heldout']
items = []
for index, source in enumerate(heldout[:3]):
    item = json.loads(json.dumps(source))
    item['case'] = f'G3_COLLISION_{index:02d}'
    source_row = item['rows']['competent_replay_reacquisition']
    source_row['outputs'][0] = source_row['outputs'][0] + '_novel'
    items.append(item)
    private[item['case']] = 'novel_commit_output_corruption'
def feature(item):
    base = item['baseline']['outputs']; replay = item['rows']['competent_replay_reacquisition']['outputs']
    return (int(any(a != z for a, z in zip(base, replay))), int(item['baseline']['artifact'] != item['rows']['competent_replay_reacquisition']['artifact']))
calibration = [x for x in public['rows'] if x['split'] == 'calibration']
labels = json.loads((RUN / 'CALIBRATION_LABELS.json').read_text())
prototypes = {labels[x['case']]: feature(x) for x in calibration}
rows = []
for item in items:
    matches = [label for label, value in prototypes.items() if value == feature(item)]
    diagnosis = matches[0] if len(matches) == 1 else 'unknown'
    rows.append({'case': item['case'], 'diagnosis': diagnosis, 'expected': private[item['case']], 'match': diagnosis == private[item['case']], 'feature': feature(item)})
OUT.mkdir(parents=True, exist_ok=True)
result = {'schema': 'kairo.g3.position_collision_probe.v1', 'rows': rows, 'private_key_used_only_for_scoring': True, 'learner_private_key_loaded': False, 'source_public_sha256': hashlib.sha256((RUN / 'PUBLIC_METRICS.json').read_bytes()).hexdigest(), 'promotion_eligible': False}
(OUT / 'RESULT.json').write_text(json.dumps(result, indent=2) + '\n')
(ROOT / 'verification' / 'AUDIT_G3_POSITION_COLLISION.json').write_text(json.dumps(result, indent=2) + '\n')
print(json.dumps({'cases': len(rows), 'matches': sum(x['match'] for x in rows), 'accuracy': sum(x['match'] for x in rows) / len(rows), 'promotion_eligible': False}, sort_keys=True))
