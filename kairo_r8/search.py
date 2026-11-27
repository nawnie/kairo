"""Fair work sharing; learned knowledge can accelerate but never certify a proposal."""
from dataclasses import dataclass

from kairo_r7.constraints import flatten
from kairo_r7.programs import ordered_programs


@dataclass
class Check:
    program: object
    index: int = 0
    memory: int = 0
    complete: bool = False
    consistent: bool = False

    def advance(self, events):
        reset, context, action, observed = events[self.index]
        if reset:
            self.memory = 0
        predicted = (self.program.output >> (2*self.memory+action)) & 1
        self.index += 1
        if predicted != observed:
            self.complete = True
            return
        self.memory = (self.program.update >> (4*self.memory+2*action+context)) & 1
        if self.index == len(events):
            self.complete = self.consistent = True


def search(records, library, mode='portfolio', budget=None):
    if mode not in ('general','learned','portfolio'):
        raise ValueError('unknown search mode')
    if budget is not None and (type(budget) is not int or budget < 0):
        raise ValueError('budget must be a nonnegative integer or None')
    events, context, impossible = flatten(records)
    kinds = ('general','learned') if mode == 'portfolio' else (mode,)
    orders = [ordered_programs(library if kind == 'learned' else None)[0] for kind in kinds]
    positions, cache = [0]*len(orders), {}
    checks, cache_skips, slots = 0, 0, 0
    per_stream = {kind:0 for kind in kinds}

    def result(status, task=None):
        return {'status':status,'candidate':task.program if task else None,
                'state':(task.memory,context,0,0) if task else None,
                'action_checks':checks,'unique_candidates_started':len(cache),
                'completed_candidates':sum(t.complete for t in cache.values()),
                'cache_skips':cache_skips,'scheduler_slots':slots,
                'checks_by_stream':per_stream,
                'preprocessing_included':False,'support_claimed':False}

    if impossible:
        return result('representation_limit')
    while True:
        active = False
        for arm, order in enumerate(orders):
            while positions[arm] < len(order):
                program = order[positions[arm]]
                task = cache.get(program)
                if task is not None and task.complete and not task.consistent:
                    positions[arm] += 1
                    cache_skips += 1
                else:
                    break
            if positions[arm] == len(order):
                continue
            active = True
            program = order[positions[arm]]
            if budget is not None and checks >= budget and events:
                return result('search_budget_exhausted')
            task = cache.setdefault(program,Check(program))
            slots += 1
            if not events:
                task.complete = task.consistent = True
            else:
                task.advance(events)
                checks += 1
                per_stream[kinds[arm]] += 1
            if task.consistent:
                return result('provisional',task)
        if not active:
            return result('representation_limit')
