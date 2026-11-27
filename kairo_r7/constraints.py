"""Infer partially assigned update/output tables directly from observation constraints.

The only branch is an as-yet unknown next-state bit. Known observations assign
output bits and reject inconsistent paths immediately. Unvisited table entries
remain free and are enumerated only after the evidence has been consumed.
"""
from itertools import product


def flatten(records):
    context = 0
    events = []
    impossible = False
    for exp, obs in records:
        if len(obs) != len(exp.actions):
            raise ValueError('observation shape mismatch')
        context ^= exp.waits
        for index, (action, row) in enumerate(zip(exp.actions, obs)):
            if len(row) != exp.reads or any(type(v) is not int or v not in (0, 1) for v in row):
                raise ValueError('invalid observed bits')
            if len(set(row)) != 1:
                impossible = True  # Exact sensor model cannot explain this.
            events.append((bool(exp.resets and index == 0), context, action, row[0]))
    if len(events) > 512:
        raise ValueError('constraint episode exceeds 512 action limit')
    return events, context, impossible


def solve(records):
    events, context, impossible = flatten(records)
    stats = {'semantic_space_size': 4096, 'action_checks': 0, 'update_branches': 0,
             'rejected_paths': 0, 'consistent_programs': 0}
    if impossible:
        return [], stats
    found = []
    def fill(table):
        unknown = [i for i, bit in enumerate(table) if bit is None]
        fixed = sum(bit << i for i, bit in enumerate(table) if bit is not None)
        for values in product((0, 1), repeat=len(unknown)):
            yield fixed | sum(bit << index for index, bit in zip(unknown, values))
    def search(index, memory, update, output):
        if index == len(events):
            for u in fill(update):
                for o in fill(output):
                    found.append((u, o, (memory, context, 0, 0)))
            return
        reset, c, action, observed = events[index]
        if reset:
            memory = 0
        stats['action_checks'] += 1
        oi = 2*memory + action
        if output[oi] is not None and output[oi] != observed:
            stats['rejected_paths'] += 1
            return
        output = list(output)
        output[oi] = observed
        ui = 4*memory + 2*action + c
        if update[ui] is not None:
            search(index+1, update[ui], update, output)
        else:
            for bit in (0, 1):
                stats['update_branches'] += 1
                extended = list(update)
                extended[ui] = bit
                search(index+1, bit, extended, output)
    search(0, 0, [None] * 8, [None] * 4)
    found.sort()
    stats['consistent_programs'] = len(found)
    return found, stats
