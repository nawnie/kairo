"""Context-dependent latent updates absent from the R6b wrapper language."""
from dataclasses import dataclass

from kairo_r6a.programs import ORIGIN, replay
from .boolean import catalog, output_signature, transfer_costs


@dataclass(frozen=True)
class Program:
    update: int
    output: int

    @property
    def family(self):
        return 'learnable_boolean_update'

    def run(self, experiment, state=ORIGIN):
        memory, context, _, _ = state
        if experiment.resets:
            memory = 0
        context ^= experiment.waits
        observations = []
        for action in experiment.actions:
            bit = (self.output >> (2*memory + action)) & 1
            memory = (self.update >> (4*memory + 2*action + context)) & 1
            observations.append(tuple([bit] * experiment.reads))
        return tuple(observations), (memory, context, 0, 0)


def all_programs():
    return tuple(Program(update, output) for update in range(256) for output in range(16))


def audit(records):
    from .constraints import solve
    raw, stats = solve(records)
    return [(Program(update, output), state) for update, output, state in raw], stats


def ordered_programs(library=None):
    costs, provenance = transfer_costs(library or {})
    base = catalog()
    output_cost = {mask: base[output_signature(mask)][0] for mask in range(16)}
    ordered = sorted(all_programs(), key=lambda p: (costs[p.update] + output_cost[p.output],
                                                   costs[p.update], p.update, p.output))
    return ordered, provenance


def propose(records, library=None, budget=128):
    if budget < 0:
        raise ValueError('budget must be nonnegative')
    ordered, provenance = ordered_programs(library)
    tested = 0
    for candidate in ordered[:budget]:
        tested += 1
        state = replay(candidate, records)
        if state is not None:
            return {'status': 'provisional', 'candidate': candidate, 'state': state,
                    'programs_tested': tested, 'macro_use': provenance.get(candidate.update)}
    return {'status': 'search_budget_exhausted', 'candidate': None, 'state': None,
            'programs_tested': tested, 'macro_use': None}
