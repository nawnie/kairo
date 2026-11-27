"""Compile bounded circuits from reusable core, context, sensor and reset nodes."""
from dataclasses import asdict, dataclass
from itertools import product

from kairo_r6a.programs import ORIGIN, Experiment, experiment_pool


@dataclass(frozen=True)
class Circuit:
    outputs: tuple
    transitions: tuple = ()
    context_mask: tuple = ()
    sensor_mask: tuple = ()
    reset_mode: str = 'reliable'

    @property
    def complexity(self):
        return (bool(self.transitions) + bool(self.context_mask) + bool(self.sensor_mask)
                + (self.reset_mode != 'reliable'))

    @property
    def family(self):
        nodes = []
        if self.transitions:
            nodes.append('history')
        if self.context_mask:
            nodes.append('context')
        if self.sensor_mask:
            nodes.append('sensor')
        if self.reset_mode != 'reliable':
            nodes.append('reset')
        return '+'.join(nodes) or 'base'

    def to_dict(self):
        return asdict(self)

    def ast(self):
        core = {'op': 'mealy', 'states': 2 if self.transitions else 1,
                'outputs': list(self.outputs), 'transitions': list(self.transitions)}
        if self.context_mask:
            core = {'op': 'context_xor', 'mask_by_action': list(self.context_mask), 'child': core}
        if self.sensor_mask:
            core = {'op': 'sensor_xor', 'mask_by_read_phase': list(self.sensor_mask), 'child': core}
        if self.reset_mode != 'reliable':
            core = {'op': 'reset_gate', 'mode': self.reset_mode, 'child': core}
        return core

    def run(self, exp, state=ORIGIN):
        memory, context, phase, pulse = state
        if self.reset_mode == 'reliable':
            if exp.resets:
                memory = 0
        elif self.reset_mode == 'double_required':
            if exp.resets == 2:
                memory = 0
        elif self.reset_mode == 'alternate_drop':
            for _ in range(exp.resets):
                pulse ^= 1
                if pulse == 0:
                    memory = 0
        else:
            raise ValueError(self.reset_mode)
        if self.context_mask:
            context ^= exp.waits
        output = []
        for a in exp.actions:
            if self.transitions:
                index = 2 * memory + a
                y = self.outputs[index]
                memory = self.transitions[index]
            else:
                y = self.outputs[a]
            if self.context_mask and context:
                y ^= self.context_mask[a]
            row = []
            for _ in range(exp.reads):
                if self.sensor_mask:
                    row.append(y ^ self.sensor_mask[phase])
                    phase = (phase + 1) % len(self.sensor_mask)
                else:
                    row.append(y)
            output.append(tuple(row))
        return tuple(output), (memory, context, phase, pulse)


def compile_language(max_complexity=3):
    """Composition rules, not a list of prewritten composed mechanisms.

    Cost: one edit to add a memory bit; one per nontrivial wrapper. Reset
    wrappers require memory. At most one wrapper of each kind. XOR context and
    sensor nodes commute, so the compiler uses one canonical ordering.
    """
    if max_complexity not in (0, 1, 2, 3):
        raise ValueError('max_complexity must be 0..3')
    cores = [(ys, ()) for ys in product((0, 1), repeat=2)]
    cores += [(ys, ts) for ts in product((0, 1), repeat=4) if ts[:2] != (0, 0)
              for ys in product((0, 1), repeat=4)]
    contexts = ((), (0, 1), (1, 0), (1, 1))
    sensors = ((),) + tuple(m for length in (2, 3) for m in product((0, 1), repeat=length)
                            if len(set(m)) > 1)
    for outputs, transitions in cores:
        resets = ('reliable', 'double_required', 'alternate_drop') if transitions else ('reliable',)
        for context, sensor, reset in product(contexts, sensors, resets):
            candidate = Circuit(outputs, transitions, context, sensor, reset)
            if candidate.complexity <= max_complexity:
                yield candidate
