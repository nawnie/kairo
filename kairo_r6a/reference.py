"""Separately implemented evaluator. Imports no learner or program interpreter.

This is software cross-checking, not a claim of an independent human review.
"""


def step(spec, experiment, state=(0, 0, 0, 0)):
    s, c, t, pulse = state
    r = experiment['resets']
    mode = spec.get('reset_mode', 'reliable')
    if mode == 'reliable' and r > 0:
        s = 0
    if mode == 'double_required' and r == 2:
        s = 0
    if mode == 'alternate_drop':
        total = pulse + r
        if total >= 2:
            s = 0
        pulse = total % 2
    family = spec['family']
    if family == 'context' and experiment['waits'] == 1:
        c = 1 - c
    rows = []
    for a in experiment['actions']:
        if family in ['history', 'reset']:
            y = spec['outputs'][s * 2 + a]
            s = spec['transitions'][s * 2 + a]
        elif family == 'context':
            y = spec['outputs'][c * 2 + a]
        else:
            y = spec['outputs'][a]
        readings = []
        for _ in range(experiment.get('reads', 1)):
            if family == 'sensor':
                readings.append((y + spec['mask'][t]) % 2)
                t = (t + 1) % len(spec['mask'])
            else:
                readings.append(y)
        rows.append(tuple(readings))
    return tuple(rows), (s, c, t, pulse)


def enumerate_specs(families=('history', 'context', 'sensor', 'reset')):
    # Integer bit decoding instead of the learner's itertools program generator.
    def bits(n, length):
        return tuple((n >> i) & 1 for i in range(length))
    specs = [{'family': 'base', 'outputs': bits(i, 2)} for i in range(4)]
    for t in range(16):
        ts = bits(t, 4)
        if ts[0] == 0 and ts[1] == 0:
            continue
        for o in range(16):
            for family in ('history', 'reset'):
                if family not in families:
                    continue
                modes = ('reliable',) if family == 'history' else ('double_required', 'alternate_drop')
                for mode in modes:
                    specs.append({'family': family, 'outputs': bits(o, 4),
                                  'transitions': ts, 'reset_mode': mode})
    if 'context' in families:
        specs.extend({'family': 'context', 'outputs': bits(i, 4)} for i in range(16))
    if 'sensor' in families:
        for length in (2, 3):
            for m in range(1, 2 ** length - 1):
                for o in range(4):
                    specs.append({'family': 'sensor', 'outputs': bits(o, 2), 'mask': bits(m, length)})
    return specs


def survivors(records, families=('history', 'context', 'sensor', 'reset')):
    result = []
    for spec in enumerate_specs(families):
        state = (0, 0, 0, 0)
        for record in records:
            obs, state = step(spec, record['experiment'], state)
            if obs != tuple(tuple(x) for x in record['observation']):
                break
        else:
            result.append((spec, state))
    return result
