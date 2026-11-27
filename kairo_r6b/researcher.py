"""Retain larger-language alternatives even while a simple explanation fits."""
from collections import Counter

from kairo_r6a.programs import ORIGIN
from kairo_r6a.researcher import Researcher
from .language import compile_language


class CompositionalResearcher(Researcher):
    def __init__(self, pool, max_complexity=3, policy='audit'):
        super().__init__(pool)
        if policy not in ('audit', 'minimal_only'):
            raise ValueError(policy)
        self.policy = policy
        self.max_complexity = max_complexity
        # Lazy regeneration risks discarding the very alternatives that falsify
        # a simpler story. The bounded language is compiled once per investigation.
        self.candidates = [(p, ORIGIN) for p in compile_language(max_complexity)]
        self.generated_counts = dict(sorted(Counter(p.complexity for p, _ in self.candidates).items()))
        self.expanded = True  # Base class must not insert its atomic language.
        self.last_minimum = 0
        self.growth_events = []

    def minimum_complexity(self):
        return min((p.complexity for p, _ in self.candidates), default=None)

    def observe(self, exp, observation):
        super().observe(exp, observation)
        current = self.minimum_complexity()
        if current != self.last_minimum:
            self.growth_events.append({'after_records': len(self.records),
                                       'previous_minimum': self.last_minimum,
                                       'minimum_required': current,
                                       'survivors': len(self.candidates)})
            self.last_minimum = current

    def minimum_candidates(self):
        minimum = self.minimum_complexity()
        return [(p, s) for p, s in self.candidates if p.complexity == minimum]

    def provisional_answers(self, questions):
        all_candidates = self.candidates
        try:
            self.candidates = self.minimum_candidates()
            result = super().answers(questions)
            return [{**a, 'status': 'provisional' if a['status'] == 'supported' else a['status']}
                    for a in result]
        finally:
            self.candidates = all_candidates

    def next_experiment(self):
        minimum = self.minimum_candidates()
        all_candidates = self.candidates
        if self.policy == 'minimal_only':
            try:
                self.candidates = minimum
                return super().next_experiment()
            finally:
                self.candidates = all_candidates
        chosen = super().next_experiment()
        if chosen is not None:
            minimum_outcomes = {p.run(chosen, s)[0] for p, s in minimum}
            all_outcomes = {p.run(chosen, s)[0] for p, s in all_candidates}
            self.last_selection = {**self.last_selection,
                                   'representation_audit': len(minimum_outcomes) == 1 and len(all_outcomes) > 1,
                                   'minimum_complexity': self.minimum_complexity(),
                                   'minimum_outcome_groups': len(minimum_outcomes)}
        return chosen

    def explanation(self):
        result = super().explanation()
        return {**result, 'minimum_complexity': self.minimum_complexity(),
                'complexity_counts': dict(sorted(Counter(p.complexity for p, _ in self.candidates).items())),
                'scope': f'all circuits within supplied edit bound {self.max_complexity}'}
