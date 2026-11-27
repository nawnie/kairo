"""Separate recursive AST execution and separate raw language enumeration."""


def execute(ast, exp, state=(0, 0, 0, 0)):
    memory, context, phase, pulse = state
    # Read wrappers from syntax, independently of Circuit.run's flat fields.
    nodes = {}
    node = ast
    while node['op'] != 'mealy':
        nodes[node['op']] = node
        node = node['child']
    reset_mode = nodes.get('reset_gate', {}).get('mode', 'reliable')
    resets = exp['resets']
    if reset_mode == 'reliable':
        memory = 0 if resets else memory
    elif reset_mode == 'double_required':
        memory = 0 if resets == 2 else memory
    else:
        if pulse + resets >= 2:
            memory = 0
        pulse = (pulse + resets) % 2
    if 'context_xor' in nodes and exp['waits']:
        context = 1 - context
    rows = []
    for action in exp['actions']:
        index = (2 * memory if node['states'] == 2 else 0) + action
        value = node['outputs'][index]
        if node['states'] == 2:
            memory = node['transitions'][index]
        if 'context_xor' in nodes and context == 1:
            value = (value + nodes['context_xor']['mask_by_action'][action]) % 2
        readings = []
        for _ in range(exp['reads']):
            if 'sensor_xor' in nodes:
                mask = nodes['sensor_xor']['mask_by_read_phase']
                readings.append((value + mask[phase]) % 2)
                phase = (phase + 1) % len(mask)
            else:
                readings.append(value)
        rows.append(tuple(readings))
    return tuple(rows), (memory, context, phase, pulse)


def language(max_complexity=3):
    def bits(number, length):
        return [(number // (2 ** i)) % 2 for i in range(length)]
    for states in (1, 2):
        for transition_code in range(1 if states == 1 else 16):
            ts = [] if states == 1 else bits(transition_code, 4)
            if states == 2 and ts[:2] == [0, 0]:
                continue
            for output_code in range(2 ** (states * 2)):
                for context_code in range(4):
                    for period in (0, 2, 3):
                        for mask_code in (range(1) if period == 0 else range(1, 2 ** period - 1)):
                            for reset_code in range(1 if states == 1 else 3):
                                depth = (states - 1) + (context_code != 0) + (period != 0) + (reset_code != 0)
                                if depth > max_complexity:
                                    continue
                                ast = {'op': 'mealy', 'states': states,
                                       'outputs': bits(output_code, states * 2), 'transitions': ts}
                                if context_code:
                                    ast = {'op': 'context_xor', 'mask_by_action': bits(context_code, 2), 'child': ast}
                                if period:
                                    ast = {'op': 'sensor_xor', 'mask_by_read_phase': bits(mask_code, period), 'child': ast}
                                if reset_code:
                                    mode = ('reliable', 'double_required', 'alternate_drop')[reset_code]
                                    ast = {'op': 'reset_gate', 'mode': mode, 'child': ast}
                                yield depth, ast


def survivors(records, max_complexity=3):
    result = []
    for depth, ast in language(max_complexity):
        state = (0, 0, 0, 0)
        for record in records:
            obs, state = execute(ast, record['experiment'], state)
            if obs != tuple(tuple(r) for r in record['observation']):
                break
        else:
            result.append((depth, ast, state))
    return result
