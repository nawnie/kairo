"""An exhaustive verifier; intentionally does not import the constraint solver."""
from .freeze import step


def audit(records):
    candidates = []
    checks = 0
    for update in range(256):
        for output in range(16):
            spec = {'update': update, 'output': output}
            memory, context = 0, 0
            matched = True
            for exp, observed in records:
                if exp.resets:
                    memory = 0
                if exp.waits:
                    context = 1 - context
                for action, row in zip(exp.actions, observed):
                    checks += 1
                    y = (output // (2 ** (2*memory+action))) % 2
                    if any(y != v for v in row):
                        matched = False
                        break
                    next_bit = (update // (2 ** (4*memory+2*action+context))) % 2
                    memory = next_bit
                if not matched:
                    break
            if matched:
                candidates.append((update, output, (memory, context, 0, 0)))
    return candidates, {'semantic_programs_tested': 4096, 'action_checks': checks}


def answers(spec, state, sequences):
    result = []
    for sequence in sequences:
        current, trace = state, []
        for exp in sequence:
            observed, current = step(spec, exp.to_dict(), current)
            trace.append(observed)
        result.append(tuple(trace))
    return result
