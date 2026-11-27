import hashlib
import json
import os
from collections import deque
from pathlib import Path

ROOT = Path(__file__).resolve().parent
OUT = os.environ.get('G1_PRODUCT_OUT', 'g1_generated_mealy_large_fresh4')
RESULT = ROOT / 'results' / OUT / 'RESULT.json'
AUDIT_NAME = os.environ.get('G1_PRODUCT_AUDIT', 'AUDIT_G1_MEALY_PRODUCT_FRESH4.json')

def audit_target(item):
    model = item['learner_result'].get('model')
    if not model:
        return {'name': item['name'], 'exact_reachable_product_equivalence': False, 'reason': 'no_model'}
    private = item['transitions']
    learned = model['transitions']
    alphabet = item['alphabet']
    queue = deque([(0, 0)])
    seen = {(0, 0)}
    checked = 0
    mismatch = None
    while queue and mismatch is None:
        target_state, learned_state = queue.popleft()
        if learned_state >= len(learned):
            mismatch = {'reason': 'missing_learned_state', 'pair': [target_state, learned_state]}
            break
        for symbol_index, symbol in enumerate(alphabet):
            target_next, target_output = private[target_state][symbol]
            learned_next, learned_output = learned[learned_state][symbol_index]
            checked += 1
            if target_output != learned_output:
                mismatch = {'reason': 'output_mismatch', 'pair': [target_state, learned_state], 'symbol': symbol, 'expected': target_output, 'actual': learned_output}
                break
            pair = (target_next, learned_next)
            if pair not in seen:
                seen.add(pair)
                queue.append(pair)
    return {'name': item['name'], 'target_states': item['states'], 'learned_states': len(learned), 'reachable_product_pairs': len(seen), 'transitions_checked': checked, 'mismatch': mismatch, 'exact_reachable_product_equivalence': mismatch is None, 'queries_relayed': item['queries_relayed'], 'learner_returncode': item['learner_returncode'], 'worker_returncode': item['worker_returncode']}

source = json.loads(RESULT.read_text())
rows = [audit_target(item) for item in source['targets']]
audit = {'schema': 'kairo.g1.generated.mealy.product.audit.v1', 'source_result_sha256': hashlib.sha256(RESULT.read_bytes()).hexdigest(), 'result_directory': OUT, 'targets': len(rows), 'rows': rows, 'all_exact_reachable_product_equivalence': bool(rows) and all(row['exact_reachable_product_equivalence'] for row in rows), 'independent_implementation': True, 'promotion_authorized': False}
(ROOT / 'verification' / AUDIT_NAME).write_text(json.dumps(audit, indent=2) + '\n')
print(json.dumps({'targets': len(rows), 'all_exact_reachable_product_equivalence': audit['all_exact_reachable_product_equivalence'], 'promotion_authorized': False}, sort_keys=True))
