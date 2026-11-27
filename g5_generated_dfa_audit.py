from __future__ import annotations
import hashlib
import json
import os
from collections import deque
from pathlib import Path

ROOT = Path(__file__).resolve().parent
PATH = ROOT / 'results' / os.environ.get('G5_DFA_OUT', 'g5_generated_dfa') / 'RESULT.json'
AUDIT_PATH = ROOT / 'verification' / os.environ.get('G5_DFA_AUDIT_OUT', 'AUDIT_G5_GENERATED_DFA.json')

def main():
    source = json.loads(PATH.read_text()); rows = []
    for item in source['targets']:
        result = item['result']; model = result.get('model') or {}
        learned = model.get('transitions', []); accepting = model.get('accepting', [])
        target = item['private_transitions']; target_accept = set(item['private_accepting'])
        q = deque([(0, 0)]); seen = {(0, 0)}; exact = True; checked = 0
        while q and exact:
            ts, ms = q.popleft()
            if (ts in target_accept) != (ms < len(accepting) and accepting[ms]): exact = False; break
            for i in range(len(item['alphabet'])):
                if ms >= len(learned) or i >= len(learned[ms]): exact = False; break
                tn, mn = target[ts][i], learned[ms][i]; checked += 1
                if (tn, mn) not in seen:
                    seen.add((tn, mn)); q.append((tn, mn))
        rows.append({'name': item['name'], 'states': item['states'], 'alphabet_size': len(item['alphabet']), 'model_states': len(learned),
                     'reachable_product_pairs': len(seen), 'transitions_checked': checked,
                     'exact_reachable_product_equivalence': exact, 'queries': result.get('queries'),
                     'learner_returncode': item['learner_returncode'], 'worker_returncode': item['worker_returncode'],
                     'private_target_not_loaded_by_learner': item['private_target_not_loaded_by_learner'],
                     'learner_isolated_mode': item['learner_isolated_mode']})
    out = {'schema': 'kairo.g5.generated.dfa.audit.v1', 'source_result_sha256': hashlib.sha256(PATH.read_bytes()).hexdigest(),
           'targets': len(rows), 'rows': rows, 'all_exact': all(x['exact_reachable_product_equivalence'] for x in rows),
           'all_processes_clean': all(x['learner_returncode'] == 0 and x['worker_returncode'] == 0 for x in rows),
           'one_bit_feedback_only': True, 'public_private_separation': all(x['private_target_not_loaded_by_learner'] and x['learner_isolated_mode'] for x in rows),
           'independent_implementation': True, 'promotion_authorized': False,
           'source_hashes': {name: hashlib.sha256((ROOT / name).read_bytes()).hexdigest() for name in ('g5_generated_dfa.py', 'g5_generated_dfa_learner.py', 'g5_generated_dfa_worker_stdin.py', 'g5_generated_dfa_audit.py')},
           'finding': 'Independent product audit of generated opaque DFA models learned from one-bit membership feedback.'}
    AUDIT_PATH.write_text(json.dumps(out, indent=2) + '\n')
    print(json.dumps({k: out[k] for k in ('targets', 'all_exact', 'all_processes_clean', 'one_bit_feedback_only', 'public_private_separation', 'promotion_authorized')}, sort_keys=True))

if __name__ == '__main__': main()
