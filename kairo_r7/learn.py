"""This CLI receives training observations only, never evaluator truth/test files."""
import argparse
from collections import defaultdict
import hashlib
import json
from pathlib import Path

from kairo_r6a.programs import Experiment
from .boolean import abstract, catalog
from .programs import audit


def canonical(value):
    return (json.dumps(value, sort_keys=True, separators=(',', ':')) + '\n').encode()


def learn(episodes, source_hash):
    usages = defaultdict(list)
    episode_receipts = []
    expressions = catalog()
    for episode in episodes:
        records = [(Experiment.from_dict(row['experiment']), tuple(tuple(v) for v in row['observation']))
                   for row in episode['initial_evidence']]
        candidates, stats = audit(records)
        updates = {p.update for p, _ in candidates}
        receipt = {'episode': episode['dataset_id'], 'observations': len(records),
                   'semantic_space_size': stats['semantic_space_size'],
                   'constraint_action_checks': stats['action_checks'],
                   'consistent_programs': len(candidates),
                   'distinct_update_functions': len(updates), 'eligible': len(updates) == 1}
        if len(updates) == 1:
            update = next(iter(updates))
            cost, expression = expressions[update]
            receipt['identified_update'] = update
            receipt['synthesized_expression'] = expression
            template, arity = abstract(expression)
            if cost >= 2 and arity >= 2:
                usages[(repr(template), arity, cost)].append((episode['dataset_id'], template))
        episode_receipts.append(receipt)
    macros = []
    for (_, arity, cost), uses in sorted(usages.items()):
        sources = sorted({episode for episode, _ in uses})
        gain = len(sources) * (cost - 1) - cost
        if gain <= 0:
            continue
        template = uses[0][1]
        mid = 'rule_' + hashlib.sha256(canonical(template)).hexdigest()[:12]
        macros.append({'id': mid, 'arity': arity, 'template': template,
                       'definition_gate_cost': cost, 'call_prior_cost': 1,
                       'source_episodes': sources, 'reuse_saving_surrogate': gain})
    result = {'schema': 'kairo.learned-library.v1', 'source_training_sha256': source_hash,
              'training_episodes': episode_receipts, 'macros': macros,
              'scope': 'learned search abstractions from identified updates; no unrestricted support claim'}
    result['content_sha256'] = hashlib.sha256(canonical(result)).hexdigest()
    return result


def load(path):
    value = json.loads(path.read_text())
    supplied = value.pop('content_sha256')
    if hashlib.sha256(canonical(value)).hexdigest() != supplied:
        raise ValueError('library content hash mismatch')
    value['content_sha256'] = supplied
    if value['schema'] != 'kairo.learned-library.v1':
        raise ValueError('unsupported library schema')
    def validate(node, arity, depth=0):
        if depth > 16 or not isinstance(node, (list, tuple)) or not node:
            raise ValueError('invalid expression')
        op = node[0]
        if op == 'arg' and len(node) == 2 and type(node[1]) is int and 0 <= node[1] < arity:
            return
        if op == 'const' and len(node) == 2 and type(node[1]) is int and node[1] in (0, 1):
            return
        required = {'not': 2, 'and': 3, 'or': 3, 'xor': 3}.get(op)
        if required != len(node):
            raise ValueError('unsupported expression')
        for child in node[1:]: validate(child, arity, depth+1)
    if len(value['macros']) > 16:
        raise ValueError('library too large')
    for macro in value['macros']:
        if type(macro['arity']) is not int or not 1 <= macro['arity'] <= 3:
            raise ValueError('unsupported macro arity')
        validate(macro['template'], macro['arity'])
    return value


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--training-public', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    raw = args.training_public.read_bytes()
    library = learn(json.loads(raw), hashlib.sha256(raw).hexdigest())
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_bytes((json.dumps(library, sort_keys=True, indent=2) + '\n').encode())
    print(json.dumps({'macros_learned': len(library['macros']), 'library_sha256': library['content_sha256'],
                      'episodes': library['training_episodes']}, indent=2))
