import hashlib
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent
SOURCE = ROOT / 'verification' / 'AUDIT_N1_FRESH_EPOCH_SWEEP.json'
source = json.loads(SOURCE.read_text())
rows = source['rows']
summary = {}
for epoch in source['epochs']:
    subset = [row for row in rows if row['epochs'] == epoch]
    raw_counts = [sum(a == b for a, b in zip(row['raw_predictions'], row['expected'])) for row in subset]
    structured_counts = [sum(a == b for a, b in zip(row['structured_predictions'], row['expected'])) for row in subset]
    raw = sum(raw_counts)
    structured = sum(structured_counts)
    summary[str(epoch)] = {'rows': len(subset), 'raw_matches': raw, 'structured_matches': structured,
                           'raw_mean': raw / (len(subset) * 6), 'structured_mean': structured / (len(subset) * 6),
                           'structured_wins': sum(s > r for s, r in zip(structured_counts, raw_counts)),
                           'structured_losses': sum(s < r for s, r in zip(structured_counts, raw_counts)),
                           'ties': sum(s == r for s, r in zip(structured_counts, raw_counts))}
out = {'schema': 'kairo.n1.fresh.epoch.sweep.independent.audit.v1',
       'source_receipt_sha256': hashlib.sha256(SOURCE.read_bytes()).hexdigest(),
       'summary': summary, 'reconstructed_from_predictions': True, 'recomputed_from_prediction_vectors': True,
       'independent_implementation': True, 'promotion_authorized': False,
       'interpretation': 'Independent aggregate replay of stored predictions against stored expected labels; diagnostic only.'}
(ROOT / 'verification' / 'AUDIT_N1_FRESH_EPOCH_SWEEP_INDEPENDENT.json').write_text(json.dumps(out, indent=2) + '\n')
print(json.dumps({'summary': summary, 'promotion_authorized': False}, sort_keys=True))
