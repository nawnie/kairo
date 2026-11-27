"""Generic output-goal planning over a learned Mealy model only."""
from collections import deque


def advance(goal, progress, output):
    if output in goal['forbid']:
        return progress, True
    if progress < len(goal['require']) and output == goal['require'][progress]:
        progress += 1
    return progress, False


def plan(model, goal, budget):
    if not goal['require']:
        return []
    queue = deque([(0, 0, [])]); seen = {(0, 0)}
    while queue:
        state, progress, prefix = queue.popleft()
        if len(prefix) >= budget:
            continue
        for action, (target, output) in zip(model.alphabet, model.transitions[state]):
            next_progress, violation = advance(goal, progress, output)
            if violation:
                continue
            word = prefix + [action]
            if next_progress == len(goal['require']):
                return word
            pair = (target, next_progress)
            if pair not in seen:
                seen.add(pair); queue.append((target, next_progress, word))
    return None
