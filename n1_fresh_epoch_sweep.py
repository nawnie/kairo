import hashlib
import json
import random
from pathlib import Path

from kairo_n0.structured import PatternHead
from kairo_r44.backprop import TraceHead

ROOT = Path(__file__).resolve().parent
DONOR = [([], 'start'), (['a'], 'new'), (['a', 'a'], 'repeat'),
         (['a', 'b'], 'new'), (['b', 'a'], 'new'), (['b', 'b'], 'repeat'),
         (['a', 'b', 'a'], 'return'), (['a', 'b', 'c'], 'all_new')]
EPOCHS = (8, 12, 20)
SEEDS = tuple(range(10))
FAMILY_SEEDS = tuple(13001 + i for i in range(12))

def family(seed):
    rng = random.Random(seed)
    x, y, z = rng.sample(list('defgh'), 3)
    return [([x], 'new'), ([x, x], 'repeat'), ([x, y], 'new'),
            ([y, x, y], 'return'), ([x, y, z], 'all_new'), ([z, z, z], 'repeat')]

def main():
    rows = []
    for epochs in EPOCHS:
        for family_seed in FAMILY_SEEDS:
            heldout = family(family_seed)
            for seed in SEEDS:
                raw = TraceHead(list('abcdefgh'), history=3, hidden_size=16, seed=9100 + seed)
                raw.fit(DONOR, epochs=epochs, learning_rate=0.08)
                structured = PatternHead(history=3, hidden_size=16, seed=9100 + seed)
                structured.fit(DONOR, epochs=epochs, learning_rate=0.08)
                raw_predictions = [raw.predict(word)['label'] for word, _ in heldout]
                structured_predictions = [structured.predict(word)['label'] for word, _ in heldout]
                expected = [label for _, label in heldout]
                rows.append({'epochs': epochs, 'family_seed': family_seed, 'seed': seed,
                             'expected': expected, 'raw_predictions': raw_predictions,
                             'structured_predictions': structured_predictions,
                             'raw_matches': sum(a == b for a, b in zip(raw_predictions, expected)),
                             'structured_matches': sum(a == b for a, b in zip(structured_predictions, expected))})
    audit = {'schema': 'kairo.n1.fresh.epoch.sweep.v1', 'epochs': list(EPOCHS),
             'families': len(FAMILY_SEEDS), 'seeds_per_family': len(SEEDS),
             'paired_runs': len(rows), 'rows': rows,
             'source_sha256': {'script': hashlib.sha256(Path(__file__).read_bytes()).hexdigest()},
             'promotion_authorized': False,
             'interpretation': 'Matched fresh-family epoch sweep; diagnostic only and not promotion evidence.'}
    (ROOT / 'verification' / 'AUDIT_N1_FRESH_EPOCH_SWEEP.json').write_text(json.dumps(audit, indent=2) + '\n')
    print(json.dumps({'epochs': list(EPOCHS), 'families': len(FAMILY_SEEDS), 'paired_runs': len(rows), 'promotion_authorized': False}, sort_keys=True))

if __name__ == '__main__': main()
