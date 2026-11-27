"""Evaluator-only variants; never copied into an agent."""
from collections import deque
from kairo_r15.environment import INITIAL, ALPHABET, step
from kairo_r18.environment import expand as consecutive


def expand(kind, threshold=None):
    if kind == 'consecutive':
        return consecutive(threshold)
    initial = (INITIAL, 0)
    ids = {initial: 's0'}; queue = deque([initial]); transitions = {}
    while queue:
        base, count = state = queue.popleft(); edges = {}
        for action in ALPHABET:
            limit = 8 if kind == 'window' else 6
            value = min(limit, count + (action == 'look' and base[:2] == (1, 1)))
            closed = value == 7 if kind == 'window' else value >= 6
            target, output = step(base, action, int(closed))
            pair = (target, value)
            if pair not in ids:
                ids[pair] = f's{len(ids)}'; queue.append(pair)
            edges[action] = [ids[pair], output]
        transitions[ids[state]] = edges
    return {'initial': 's0', 'alphabet': ALPHABET, 'transitions': transitions}
