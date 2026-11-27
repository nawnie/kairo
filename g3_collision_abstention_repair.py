import hashlib
import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
RUN = ROOT / 'results' / 'g3_position_variation'
COLLISION = ROOT / 'results' / 'g3_position_collision_probe' / 'RESULT.json'
OUT = ROOT / 'results' / 'g3_collision_abstention_repair'

def shape(value):
    value = str(value)
    if value.startswith('branch_'): return 'branch_alias'
    if value.startswith('OBS_ALIAS_'): return 'branch_alias'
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

collision = json.loads(COLLISION.read_text())
OUT.mkdir(parents=True, exist_ok=True)
public_collision = [{'case': x['case'], 'feature': x['feature']} for x in collision['rows']]
(OUT / 'COLLISION_PUBLIC.json').write_text(json.dumps(public_collision, indent=2) + '\n')
learner = subprocess.run([sys.executable, str(ROOT / 'g3_collision_abstention_learner.py')], check=True, capture_output=True, text=True)
learner_output = json.loads((OUT / 'LEARNER_PUBLIC_SEPARATED.json').read_text())
private_key = json.loads((RUN / 'CAUSE_KEY.private.json').read_text())
private_labels = {x['case']: x['cause'] for x in private_key}
known = learner_output['known_predictions']
collision_predictions = learner_output['collision_predictions']
known_matches = sum(x['diagnosis'] == private_labels[x['case']] for x in known)
collision_labels = {x['case']: x['expected'] for x in collision['rows']}
collision_rows = [
    {'case': x['case'], 'diagnosis': x['diagnosis'], 'expected': collision_labels[x['case']], 'abstained': x['diagnosis'] == 'unknown'}
    for x in collision_predictions
]
result = {'schema': 'kairo.g3.collision_abstention_repair.v2', 'known_predictions': known, 'known_matches': known_matches, 'known_cases': len(known), 'collision_rows': collision_rows, 'collision_abstentions': sum(x['abstained'] for x in collision_rows), 'collision_cases': len(collision_rows), 'learner_private_key_loaded': learner_output['private_key_loaded'], 'private_key_used_only_for_scoring': True, 'learner_command': [sys.executable, str(ROOT / 'g3_collision_abstention_learner.py')], 'learner_returncode': learner.returncode, 'public_collision_sha256': hashlib.sha256((OUT / 'COLLISION_PUBLIC.json').read_bytes()).hexdigest(), 'source_public_sha256': hashlib.sha256((RUN / 'PUBLIC_METRICS.json').read_bytes()).hexdigest(), 'promotion_eligible': False}
(OUT / 'RESULT.json').write_text(json.dumps(result, indent=2) + '\n')
(ROOT / 'verification' / 'AUDIT_G3_COLLISION_ABSTENTION_REPAIR.json').write_text(json.dumps(result, indent=2) + '\n')
print(json.dumps({'known_cases': result['known_cases'], 'known_matches': result['known_matches'], 'collision_cases': result['collision_cases'], 'collision_abstentions': result['collision_abstentions'], 'promotion_eligible': False}, sort_keys=True))
