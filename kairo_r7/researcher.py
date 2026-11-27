"""Reuse Kairo's active intervention policy with a constraint-derived model set."""
from kairo_r6a.researcher import Researcher
from .programs import audit


class ConstraintResearcher(Researcher):
    def __init__(self, pool, records=()):
        super().__init__(pool)
        self.records = list(records)
        self.expanded = True
        self.candidates, self.last_constraint_stats = audit(self.records)
        self.total_action_checks = self.last_constraint_stats['action_checks']

    def observe(self, exp, observation):
        obs = tuple(tuple(row) for row in observation)
        proposed_records = self.records + [(exp, obs)]
        candidates, stats = audit(proposed_records)
        # Commit only after shape validation and solving complete successfully.
        self.records = proposed_records
        self.candidates = candidates
        self.last_constraint_stats = stats
        self.total_action_checks += stats['action_checks']

    def explanation(self):
        return {'status': 'representation_limit' if not self.candidates else
                'behavior_support_requires_unanimity',
                'candidate_count': len(self.candidates),
                'distinct_update_functions': len({p.update for p, _ in self.candidates}),
                'scope': '4096 context-dependent Boolean update/output programs',
                'constraint_action_checks_total': self.total_action_checks}
