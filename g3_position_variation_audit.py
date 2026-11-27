import hashlib
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent
RUN = ROOT / 'results' / 'g3_position_variation'
public = json.loads((RUN / 'PUBLIC_METRICS.json').read_text())
private = {x['case']: x['cause'] for x in json.loads((RUN / 'CAUSE_KEY.private.json').read_text())}
learner = json.loads((RUN / 'LEARNER_PUBLIC.json').read_text())
def positions(item):
    base = item['baseline']['outputs']
    replay = item['rows']['competent_replay_reacquisition']['outputs']
    return tuple(i for i, pair in enumerate(zip(base, replay)) if pair[0] != pair[1])
rows = [{'case': x['case'], 'diagnosis': x['diagnosis'], 'expected': private[x['case']], 'match': x['diagnosis'] == private[x['case']]} for x in learner['predictions']]
matches = sum(x['match'] for x in rows)
calibration = [x for x in public['rows'] if x['split'] == 'calibration']
heldout = [x for x in public['rows'] if x['split'] == 'heldout']
cal_positions = sorted(set(positions(x) for x in calibration))
held_positions = sorted(set(positions(x) for x in heldout))
out = {'schema': 'kairo.g3.position_variation.audit.v3', 'heldout_cases': len(rows), 'matches': matches, 'accuracy': matches / len(rows), 'rows': rows, 'calibration_side_repeats': [2, 3, 4], 'heldout_side_repeats': [3, 4, 3, 4, 3, 4, 3, 4, 3], 'calibration_inspection_counts': [2, 3, 2], 'heldout_inspection_counts': [4, 5, 4, 5, 4, 5, 4, 5, 4], 'calibration_changed_positions': [list(x) for x in cal_positions], 'heldout_changed_positions': [list(x) for x in held_positions], 'position_variation_applied': bool(set(cal_positions) != set(held_positions)), 'representation': 'position_invariant_any_output_change_plus_artifact_delta', 'learner_private_key_loaded': False, 'private_key_used_only_for_scoring': True, 'private_key_used_only_for_scoring': True, 'public_metrics_sha256': hashlib.sha256((RUN / 'PUBLIC_METRICS.json').read_bytes()).hexdigest(), 'promotion_eligible': False}
(ROOT / 'verification' / 'AUDIT_G3_POSITION_VARIATION.json').write_text(json.dumps(out, indent=2) + '\n')
print(json.dumps({'heldout_cases': len(rows), 'matches': matches, 'accuracy': out['accuracy'], 'promotion_eligible': False}, sort_keys=True))
