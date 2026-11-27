import hashlib
import json
import random
from pathlib import Path
from kairo_n0.structured import PatternHead
from kairo_r44.backprop import TraceHead

ROOT = Path(__file__).resolve().parent
RECEIPT = ROOT / 'verification' / 'AUDIT_N1_EPOCH12_FRESH.json'
DONOR = [([], 'start'), (['a'], 'new'), (['a', 'a'], 'repeat'), (['a', 'b'], 'new'),
         (['b', 'a'], 'new'), (['b', 'b'], 'repeat'), (['a', 'b', 'a'], 'return'),
         (['a', 'b', 'c'], 'all_new')]

def family(seed):
    x, y, z = random.Random(seed).sample(list('defgh'), 3)
    return [([x], 'new'), ([x, x], 'repeat'), ([x, y], 'new'),
            ([y, x, y], 'return'), ([x, y, z], 'all_new'), ([z, z, z], 'repeat')]

source = json.loads(RECEIPT.read_text())
expected_rows = {(row['family_seed'], row['seed']): row for row in source['rows']}
checks = []
for family_seed in source['family_seeds']:
    heldout = family(family_seed)
    for seed in source['seeds']:
        raw = TraceHead(list('abcdefgh'), history=3, hidden_size=16, seed=9100 + seed)
        raw.fit(DONOR, epochs=source['epochs'], learning_rate=source['learning_rate'])
        structured = PatternHead(history=3, hidden_size=16, seed=9100 + seed)
        structured.fit(DONOR, epochs=source['epochs'], learning_rate=source['learning_rate'])
        raw_predictions = [raw.predict(word)['label'] for word, _ in heldout]
        structured_predictions = [structured.predict(word)['label'] for word, _ in heldout]
        recorded = expected_rows[(family_seed, seed)]
        checks.append({'family_seed': family_seed, 'seed': seed,
                       'expected_matches': [label for _, label in heldout] == recorded['expected'],
                       'raw_predictions_match': raw_predictions == recorded['raw_predictions'],
                       'structured_predictions_match': structured_predictions == recorded['structured_predictions']})
out = {'schema': 'kairo.n1.epoch12.fresh.execution.replay.v1',
       'source_receipt_sha256': hashlib.sha256(RECEIPT.read_bytes()).hexdigest(),
       'checks': checks, 'rows': len(checks), 'family_count': len(source['family_seeds']), 'seed_count': len(source['seeds']),
       'epochs': source['epochs'], 'learning_rate': source['learning_rate'],
       'all_expected_match': all(x['expected_matches'] for x in checks),
       'all_raw_predictions_match': all(x['raw_predictions_match'] for x in checks),
       'all_structured_predictions_match': all(x['structured_predictions_match'] for x in checks),
       'reran_training': True, 'promotion_authorized': False,
       'source_hashes': {str(path.relative_to(ROOT)).replace('\\', '/'): hashlib.sha256(path.read_bytes()).hexdigest() for path in (Path(__file__), ROOT / 'n1_epoch12_fresh.py', ROOT / 'kairo_r44' / 'backprop.py', ROOT / 'kairo_n0' / 'structured.py')},
       'interpretation': 'Independent execution replay of the fixed-config training and family generation; bounded evidence only.'}
(ROOT / 'verification' / 'AUDIT_N1_EPOCH12_FRESH_EXECUTION_REPLAY.json').write_text(json.dumps(out, indent=2) + '\n')
print(json.dumps({k: out[k] for k in ('rows', 'all_expected_match', 'all_raw_predictions_match', 'all_structured_predictions_match', 'reran_training', 'promotion_authorized')}, sort_keys=True))
