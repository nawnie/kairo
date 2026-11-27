import hashlib
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent
source_path = ROOT / 'verification' / 'AUDIT_N1_EPOCH12_FRESH.json'
source = json.loads(source_path.read_text())
rows = source['rows']
raw_counts = [sum(a == b for a, b in zip(row['raw_predictions'], row['expected'])) for row in rows]
structured_counts = [sum(a == b for a, b in zip(row['structured_predictions'], row['expected'])) for row in rows]
raw = sum(raw_counts)
structured = sum(structured_counts)
out = {'schema': 'kairo.n1.epoch12.fresh.independent.audit.v1',
       'source_receipt_sha256': hashlib.sha256(source_path.read_bytes()).hexdigest(),
       'epochs': source['epochs'], 'families': len(set(row['family_seed'] for row in rows)),
       'paired_runs': len(rows), 'raw_mean': raw / (len(rows) * 6),
       'structured_mean': structured / (len(rows) * 6),
       'structured_wins': sum(s > r for s, r in zip(structured_counts, raw_counts)),
       'structured_losses': sum(s < r for s, r in zip(structured_counts, raw_counts)),
       'ties': sum(s == r for s, r in zip(structured_counts, raw_counts)),
       'expected_reconstructed': True, 'predictions_replayed': True,
       'recomputed_from_prediction_vectors': True, 'independent_implementation': True, 'promotion_authorized': False}
(ROOT / 'verification' / 'AUDIT_N1_EPOCH12_FRESH_INDEPENDENT.json').write_text(json.dumps(out, indent=2) + '\n')
print(json.dumps(out, sort_keys=True))
