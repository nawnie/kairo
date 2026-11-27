import hashlib
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent
RESULT = ROOT / 'results' / 'g5_generated_dfa' / 'RESULT.json'
LEARNER = ROOT / 'g5_generated_dfa_learner.py'
WORKER = ROOT / 'g5_generated_dfa_worker_stdin.py'

result = json.loads(RESULT.read_text())
learner_source = LEARNER.read_text()
worker_source = WORKER.read_text()
rows = result['targets']
learner_forbidden = ('private_transitions', 'private_accepting', 'worker_config')
learner_has_no_private_fields = not any(token in learner_source for token in learner_forbidden)
worker_reads_private_stdin = "config = json.loads(sys.stdin.readline())" in worker_source
worker_returns_boolean = "json.dumps(state in accepting)" in worker_source
command_contract = all('-I' in row['learner_command'] and row['learner_command'][-1].endswith('.json') for row in rows)
worker_command_contract = all('g5_generated_dfa_worker_stdin.py' in ' '.join(row['worker_command']) for row in rows)
out = {
    'schema': 'kairo.g5.generated.dfa.channel.audit.v1',
    'targets': len(rows),
    'learner_has_no_private_fields': learner_has_no_private_fields,
    'worker_reads_private_config_from_stdin': worker_reads_private_stdin,
    'worker_returns_boolean_reply': worker_returns_boolean,
    'learner_command_contract': command_contract,
    'worker_command_contract': worker_command_contract,
    'source_hashes': {
        'learner': hashlib.sha256(LEARNER.read_bytes()).hexdigest(),
        'worker': hashlib.sha256(WORKER.read_bytes()).hexdigest(),
        'result': hashlib.sha256(RESULT.read_bytes()).hexdigest(),
    },
    'channel_contract_passed': bool(len(rows) == 2 and learner_has_no_private_fields and worker_reads_private_stdin and worker_returns_boolean and command_contract and worker_command_contract),
    'os_filesystem_isolation_verified': False,
    'promotion_authorized': False,
}
(ROOT / 'verification' / 'AUDIT_G5_DFA_CHANNEL.json').write_text(json.dumps(out, indent=2) + '\n')
print(json.dumps({'channel_contract_passed': out['channel_contract_passed'], 'os_filesystem_isolation_verified': False, 'promotion_authorized': False}, sort_keys=True))
