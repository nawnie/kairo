"""Grow the composition bound when evidence fails OR apparent agreement needs audit."""
from collections import Counter

from kairo_r6a.programs import replay
from .language import compile_language
from .researcher import CompositionalResearcher


class GrowingResearcher(CompositionalResearcher):
    def __init__(self, pool, maximum_bound=3):
        if maximum_bound not in (0, 1, 2, 3):
            raise ValueError(maximum_bound)
        super().__init__(pool, 0, 'audit')
        self.maximum_bound = maximum_bound
        self.compile_events = []

    def _grow(self, reason):
        if self.max_complexity >= self.maximum_bound:
            return False
        previous = self.max_complexity
        self.max_complexity += 1
        generated = list(compile_language(self.max_complexity))
        self.candidates = [(p, state) for p in generated
                           if (state := replay(p, self.records)) is not None]
        self.generated_counts = dict(sorted(Counter(p.complexity for p in generated).items()))
        self.compile_events.append({'after_records': len(self.records), 'reason': reason,
                                    'previous_bound': previous, 'compiled_bound': self.max_complexity,
                                    'generated': len(generated), 'consistent': len(self.candidates)})
        current = self.minimum_complexity()
        if current != self.last_minimum:
            self.growth_events.append({'after_records': len(self.records),
                                       'previous_minimum': self.last_minimum, 'minimum_required': current,
                                       'survivors': len(self.candidates)})
            self.last_minimum = current
        return True

    def observe(self, exp, observation):
        super().observe(exp, observation)
        while not self.candidates and self._grow('observed_counterexample_exhausted_language'):
            pass

    def next_experiment(self):
        while True:
            exp = super().next_experiment()
            if exp is not None or not self._grow('audit_apparent_agreement_against_next_language'):
                return exp

    def answers(self, questions):
        answers = super().answers(questions)
        if self.max_complexity < self.maximum_bound:
            return [{**a, 'status': 'provisional' if a['status'] == 'supported' else a['status'],
                     'reason': 'larger_composition_bounds_not_yet_audited'} for a in answers]
        return answers

    def explanation(self):
        result = super().explanation()
        if self.max_complexity < self.maximum_bound and self.candidates:
            result['status'] = 'provisional_pending_larger_language_audit'
        return {**result, 'compiled_bound': self.max_complexity, 'maximum_bound': self.maximum_bound,
                'larger_bounds_audited': self.max_complexity == self.maximum_bound}
