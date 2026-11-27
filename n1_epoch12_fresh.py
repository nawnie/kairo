import hashlib
import json
import random
from pathlib import Path
from kairo_n0.structured import PatternHead
from kairo_r44.backprop import TraceHead

ROOT = Path(__file__).resolve().parent
DONOR = [([], 'start'), (['a'], 'new'), (['a', 'a'], 'repeat'), (['a', 'b'], 'new'),
         (['b', 'a'], 'new'), (['b', 'b'], 'repeat'), (['a', 'b', 'a'], 'return'),
         (['a', 'b', 'c'], 'all_new')]

def family(seed):
    x, y, z = random.Random(seed).sample(list('defgh'), 3)
    return [([x], 'new'), ([x, x], 'repeat'), ([x, y], 'new'),
            ([y, x, y], 'return'), ([x, y, z], 'all_new'), ([z, z, z], 'repeat')]

rows = []
for family_seed in range(14001, 14013):
    heldout = family(family_seed)
    for seed in range(10):
        raw = TraceHead(list('abcdefgh'), history=3, hidden_size=16, seed=9100 + seed)
        raw.fit(DONOR, epochs=12, learning_rate=0.08)
        structured = PatternHead(history=3, hidden_size=16, seed=9100 + seed)
        structured.fit(DONOR, epochs=12, learning_rate=0.08)
        expected = [label for _, label in heldout]
        raw_predictions = [raw.predict(word)['label'] for word, _ in heldout]
        structured_predictions = [structured.predict(word)['label'] for word, _ in heldout]
        rows.append({'family_seed': family_seed, 'seed': seed, 'expected': expected,
                     'raw_predictions': raw_predictions, 'structured_predictions': structured_predictions,
                     'raw_matches': sum(a == b for a, b in zip(raw_predictions, expected)),
                     'structured_matches': sum(a == b for a, b in zip(structured_predictions, expected))})
out = {'schema': 'kairo.n1.epoch12.fresh.v1', 'epochs': 12, 'learning_rate': 0.08,
       'family_seeds': list(range(14001, 14013)), 'seeds': list(range(10)),
       'paired_runs': len(rows), 'rows': rows,
       'protocol_sha256': hashlib.sha256((ROOT / 'N1_EPOCH12_FRESH_PROTOCOL.md').read_bytes()).hexdigest(),
       'source_sha256': hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
       'promotion_authorized': False, 'interpretation': 'Frozen-config fresh-family diagnostic; no post-result tuning.'}
(ROOT / 'verification' / 'AUDIT_N1_EPOCH12_FRESH.json').write_text(json.dumps(out, indent=2) + '\n')
print(json.dumps({'epochs': 12, 'families': 12, 'paired_runs': len(rows), 'promotion_authorized': False}, sort_keys=True))
