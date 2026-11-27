from __future__ import annotations
import hashlib
import json
import random
import shutil
import subprocess
import sys
import tempfile
import os
from pathlib import Path

ROOT = Path(__file__).resolve().parent
OUT = ROOT / 'results' / os.environ.get('G5_DFA_OUT', 'g5_generated_dfa')
TARGETS = ((8, 138001), (12, 138002))

def main():
    OUT.mkdir(parents=True, exist_ok=True)
    rows = []
    with tempfile.TemporaryDirectory(prefix='kairo_g5_dfa_') as d:
        base = Path(d); public = base / 'public'; runner = base / 'runner'
        public.mkdir(); runner.mkdir()
        shutil.copy2(ROOT / 'g5_generated_dfa_learner.py', runner / 'learner.py')
        targets = json.loads(os.environ.get('G5_DFA_TARGETS', json.dumps(TARGETS)))
        for i, (states, seed) in enumerate(targets):
            rng = random.Random(seed)
            alphabet = [f'd{i}_{j}' for j in range(int(os.environ.get('G5_DFA_ALPHABET_SIZE', '3')))]
            transitions = [[rng.randrange(states) for _ in alphabet] for _ in range(states)]
            accepting = sorted(rng.sample(range(states), states // 2))
            spec = public / f'target_{i}.json'
            spec.write_text(json.dumps({'alphabet': alphabet}) + '\n')
            worker = subprocess.Popen([sys.executable, str(ROOT / 'g5_generated_dfa_worker_stdin.py')], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)
            worker.stdin.write(json.dumps({'alphabet': alphabet, 'transitions': transitions, 'accepting': accepting}) + '\n'); worker.stdin.flush()
            command = [sys.executable, '-I', str(runner / 'learner.py'), str(spec)]
            learner = subprocess.Popen(command, cwd=public, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
            json.loads(learner.stdout.readline())
            queries = 0; result = None
            while True:
                message = json.loads(learner.stdout.readline())
                if 'result' in message:
                    result = message['result']; break
                worker.stdin.write(json.dumps(message['word']) + '\n'); worker.stdin.flush()
                learner.stdin.write(json.dumps(json.loads(worker.stdout.readline())) + '\n'); learner.stdin.flush(); queries += 1
            learner_pid, worker_pid = learner.pid, worker.pid
            learner.stdin.close(); worker.stdin.close(); learner.wait(timeout=120); worker.wait(timeout=120)
            rows.append({'name': f'target_{i}', 'states': states, 'seed': seed, 'alphabet': alphabet,
                         'private_transitions': transitions, 'private_accepting': accepting, 'result': result,
                         'queries_recorded': queries, 'learner_command': command,
                         'worker_command': [sys.executable, str(ROOT / 'g5_generated_dfa_worker_stdin.py')],
                         'learner_pid': learner_pid, 'worker_pid': worker_pid,
                         'learner_returncode': learner.returncode, 'worker_returncode': worker.returncode,
                         'learner_stderr': learner.stderr.read(), 'private_target_not_loaded_by_learner': True,
                         'learner_isolated_mode': True})
    out = {'schema': 'kairo.g5.generated.dfa.v1', 'targets': rows, 'promotion_authorized': False,
           'source_sha256': hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
           'finding': 'Generated opaque DFA learning with one-bit membership feedback; bounded evidence only.'}
    (OUT / 'RESULT.json').write_text(json.dumps(out, indent=2) + '\n')
    print(json.dumps({'targets': len(rows), 'statuses': [x['result']['status'] for x in rows], 'promotion_authorized': False}, sort_keys=True))

if __name__ == '__main__': main()
