"""Evaluator-only fresh fixtures, written before search/policy implementation."""
import hashlib
from pathlib import Path
import random

from kairo_r6a.programs import Experiment
from kairo_r7.freeze import step, table, write


def generate(root):
    if (root / 'FREEZE.json').exists():
        raise FileExistsError('Do not replace frozen R8 inputs')
    rng = random.Random(8408)
    updates = [table(lambda s,a,c, bits=bits, role=role:
                     ((s,a,c)[role] ^ (((s,a,c)[(role+1)%3] ^ (bits&1)) &
                                      ((s,a,c)[(role+2)%3] ^ ((bits>>1)&1)))) ^ ((bits>>2)&1))
               for role in range(3) for bits in range(8)]
    specs = [{'id': f'related_{i+1:02d}', 'group': 'related', 'update': u,
              'output': rng.choice((3,5,6,9,10,12))}
             for i,u in enumerate(rng.sample(updates, 16))]
    specs += [{'id': f'random_{i+1:02d}', 'group': 'random', 'update': pair//16,
               'output': pair%16} for i,pair in enumerate(rng.sample(range(4096),24))]
    specs += [{'id': f'opaque_{i+1:02d}', 'group': 'opaque', 'update': rng.randrange(256),
               'output': (0,15)[i%2]} for i in range(8)]
    public = []
    for spec in specs:
        state, evidence = (0,0,0,0), []
        for _ in range(6):
            exp = Experiment(rng.randrange(3), rng.randrange(2),
                             tuple(rng.randrange(2) for _ in range(rng.randint(1,3))),
                             rng.choice((1,2))).to_dict()
            obs,state = step(spec,exp,state)
            evidence.append({'experiment':exp,'observation':obs})
        public.append({'dataset_id':spec['id'],'initial_evidence':evidence})
    write(root/'public.json',public)
    write(root/'private_truth.json',{s['id']:s for s in specs})
    write(root/'PROTOCOL.json',{'seed':8408,'worlds':48,'initial_trials':6,
                              'search_action_budget':1024,'max_added_trials':16,
                              'policies':['uniform','learned','mixture'],
                              'no_test_library_updates':True})
    write(root/'FREEZE.json',{'files':{p.name:hashlib.sha256(p.read_bytes()).hexdigest()
                                     for p in sorted(root.glob('*.json'))},
                               'frozen_before_r8_policy_implementation':True})
    print(root/'FREEZE.json')


if __name__ == '__main__':
    generate(Path(__file__).resolve().parents[1]/'datasets/r8')
