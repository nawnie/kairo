"""Evaluator-only specification, frozen before implementation of library learning."""
import hashlib
import json
from pathlib import Path
import random

from kairo_r6a.programs import Experiment


def write(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes((json.dumps(value, indent=2, sort_keys=True) + '\n').encode())


def table(function):
    return sum(int(function(s, a, c)) << (4*s + 2*a + c)
               for s in (0, 1) for a in (0, 1) for c in (0, 1))


def step(spec, exp, state=(0, 0, 0, 0)):
    # Separate evaluator definition; no learner, compiler or learned library.
    memory, context, _, _ = state
    if exp['resets']:
        memory = 0
    if exp['waits']:
        context = 1 - context
    rows = []
    for action in exp['actions']:
        output = (spec['output'] // (2 ** (memory * 2 + action))) % 2
        address = memory * 4 + action * 2 + context
        memory = (spec['update'] // (2 ** address)) % 2
        rows.append(tuple(output for _ in range(exp['reads'])))
    return tuple(rows), (memory, context, 0, 0)


def generate(root):
    root.mkdir(parents=True, exist_ok=True)
    if (root / 'FREEZE.json').exists():
        raise FileExistsError('Frozen fixtures exist; never silently replace them')
    rng = random.Random(7307)
    protocol = [Experiment(rng.choice((0, 1, 2)), rng.randrange(2),
                           tuple(rng.randrange(2) for _ in range(rng.randint(1, 3))),
                           rng.choice((1, 2))).to_dict() for _ in range(20)]
    update = table(lambda s, a, c: s ^ (a & c))
    # Four different observation maps, one latent update relation to discover.
    training = [{'id': f'train_{i:02d}', 'update': update, 'output': output}
                for i, output in enumerate((12, 3, 6, 9), 1)]
    functions = [lambda s,a,c: s ^ (a & (1-c)), lambda s,a,c: s ^ ((1-a) & c),
                 lambda s,a,c: s ^ ((1-a) & (1-c)), lambda s,a,c: a ^ (s & c),
                 lambda s,a,c: a ^ (s & (1-c)), lambda s,a,c: c ^ (s & a),
                 lambda s,a,c: c ^ (s & (1-a)), lambda s,a,c: 1 ^ s ^ (a & c)]
    transfer = [{'id': f'transfer_{i:02d}', 'update': table(f), 'output': (12, 6)[i % 2],
                 'group': 'structural_transfer'} for i, f in enumerate(functions, 1)]
    # Negative transfer: tasks outside the intended reusable XOR/AND pattern.
    controls = [lambda s,a,c: (s & a) | (s & c) | (a & c),
                lambda s,a,c: s ^ a ^ c, lambda s,a,c: (s | a) & (1-c)]
    transfer += [{'id': f'control_{i:02d}', 'update': table(f), 'output': 12,
                  'group': 'unfamiliar_rule'} for i, f in enumerate(controls, 1)]
    random_updates = random.Random(7308).sample(range(256), 16)
    transfer += [{'id': f'random_{i:02d}', 'update': update, 'output': 12,
                  'group': 'random_update'} for i, update in enumerate(random_updates, 1)]
    def public(specs):
        rows = []
        for spec in specs:
            state = (0, 0, 0, 0)
            evidence = []
            for exp in protocol:
                observed, state = step(spec, exp, state)
                evidence.append({'experiment': exp, 'observation': [list(x) for x in observed]})
            rows.append({'dataset_id': spec['id'], 'initial_evidence': evidence})
        return rows
    write(root / 'training_public.json', public(training))
    write(root / 'transfer_public.json', public(transfer))
    write(root / 'private_truth.json', {s['id']: s for s in training + transfer})
    write(root / 'PROTOCOL.json', {'seed': 7307, 'initial_trials': 20, 'protocol': protocol,
                                  'proposal_budget': 128, 'training_episodes': 4,
                                  'transfer_episodes': len(transfer), 'max_added_trials': 16,
                                  'fairness': 'Both orderings search the same 4096 semantic programs; audit work counted separately',
                                  'learner_inputs': 'public observations, controls, persisted learned library only'})
    hashes = {p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in sorted(root.glob('*.json'))}
    write(root / 'FREEZE.json', {'files': hashes, 'frozen_before_library_implementation': True})
    print(json.dumps({'root': str(root), 'hashes': hashes}, indent=2))


if __name__ == '__main__':
    generate(Path(__file__).resolve().parents[1] / 'datasets/r7')
