"""A supplied repair language; programs are enumerated, never selected by truth."""
from dataclasses import asdict, dataclass
from itertools import product

from Kairo_Discovery_Lab_R5_Endogenous_Explanations.kairo_r5.models import Experiment

# local memory, external context, read phase, reset phase
ORIGIN = (0, 0, 0, 0)


@dataclass(frozen=True)
class Program:
    family: str
    outputs: tuple
    transitions: tuple = ()
    mask: tuple = ()
    reset_mode: str = 'reliable'

    def to_dict(self):
        return asdict(self)

    def run(self, exp, state=ORIGIN):
        local, context, phase, reset_phase = state
        if self.reset_mode == 'double_required':
            if exp.resets == 2:
                local = 0
        elif self.reset_mode == 'alternate_drop':
            for _ in range(exp.resets):
                reset_phase ^= 1
                if reset_phase == 0:
                    local = 0
        elif exp.resets:
            local = 0
        if self.family == 'context':
            context ^= exp.waits
        observation = []
        for action in exp.actions:
            if self.family in ('history', 'reset'):
                index = 2 * local + action
                true_y = self.outputs[index]
                local = self.transitions[index]
            elif self.family == 'context':
                true_y = self.outputs[2 * context + action]
            else:
                true_y = self.outputs[action]
            row = []
            for _ in range(exp.reads):
                if self.family == 'sensor':
                    row.append(true_y ^ self.mask[phase])
                    phase = (phase + 1) % len(self.mask)
                else:
                    row.append(true_y)
            observation.append(tuple(row))
        return tuple(observation), (local, context, phase, reset_phase)


def grammar(include_base=True, families=('history', 'context', 'sensor', 'reset')):
    """Enumerate all programs in each finite repair grammar, including aliases.

    Reachable two-state machines have a transition from reset state 0 to 1.
    Keeping behavioral aliases avoids silently equating explanation with behavior.
    """
    if include_base:
        for ys in product((0, 1), repeat=2):
            yield Program('base', ys)
    if 'history' in families or 'reset' in families:
        for ts in product((0, 1), repeat=4):
            if ts[:2] == (0, 0):
                continue
            for ys in product((0, 1), repeat=4):
                if 'history' in families:
                    yield Program('history', ys, ts)
                if 'reset' in families:
                    for mode in ('double_required', 'alternate_drop'):
                        yield Program('reset', ys, ts, reset_mode=mode)
    if 'context' in families:
        for ys in product((0, 1), repeat=4):
            yield Program('context', ys)
    if 'sensor' in families:
        for period in (2, 3):
            for mask in product((0, 1), repeat=period):
                if len(set(mask)) == 1:
                    continue
                for ys in product((0, 1), repeat=2):
                    yield Program('sensor', ys, mask=mask)


def experiment_pool():
    pool = [Experiment(r, w, a, reads)
            for r, w, reads in product((0, 1, 2), (0, 1), (1, 2))
            for n in (1, 2, 3) for a in product((0, 1), repeat=n)]
    return tuple(sorted(pool, key=lambda e: (cost(e), e.key())))


def cost(exp):
    return exp.resets + exp.waits + len(exp.actions) * exp.reads


def replay(program, records):
    state = ORIGIN
    for exp, observed in records:
        predicted, state = program.run(exp, state)
        if predicted != observed:
            return None
    return state
