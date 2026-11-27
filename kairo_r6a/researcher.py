"""Truth-blind synthesis, active discrimination and exact pair equivalence."""
from collections import Counter, deque

from .programs import ORIGIN, cost, grammar, replay


def distinguishing_sequence(left, right, pool):
    """Shortest experiment sequence, or None after exhaustive finite-state BFS.

    This is exact for the supplied pool. No depth cutoff is labeled equivalence.
    Every state component is finite. Only branches with equal observations need
    exploration: a different observation is already a distinguishing witness.
    """
    lp, ls = left
    rp, rs = right
    queue = deque([(ls, rs, ())])
    seen = {(ls, rs)}
    while queue:
        lstate, rstate, path = queue.popleft()
        for exp in pool:
            lo, ln = lp.run(exp, lstate)
            ro, rn = rp.run(exp, rstate)
            if lo != ro:
                return path + (exp,)
            key = (ln, rn)
            if key not in seen:
                seen.add(key)
                queue.append((ln, rn, path + (exp,)))
    return None


class Researcher:
    def __init__(self, pool, families=('history', 'context', 'sensor', 'reset')):
        self.pool = tuple(pool)
        self.families = tuple(families)
        self.records = []
        self.candidates = [(p, ORIGIN) for p in grammar(families=())]
        self.expanded = False
        self.growth_events = []
        self.last_selection = None

    def observe(self, exp, observation):
        observation = tuple(tuple(row) for row in observation)
        if len(observation) != len(exp.actions) or any(
                len(row) != exp.reads or any(type(x) is not int or x not in (0, 1) for x in row)
                for row in observation):
            raise ValueError('observation shape/bits do not match experiment')
        self.records.append((exp, observation))
        survivors = []
        for program, state in self.candidates:
            predicted, after = program.run(exp, state)
            if predicted == observation:
                survivors.append((program, after))
        self.candidates = survivors
        if not survivors and not self.expanded:
            self.expanded = True
            generated = list(grammar(include_base=False, families=self.families))
            self.candidates = [(p, s) for p in generated
                               if (s := replay(p, self.records)) is not None]
            self.growth_events.append({
                'after_records': len(self.records),
                'trigger': 'base_grammar_has_zero_consistent_programs',
                'generated_by_family': dict(sorted(Counter(p.family for p in generated).items())),
                'consistent_by_family': self.family_counts(),
            })

    def family_counts(self):
        return dict(sorted(Counter(p.family for p, _ in self.candidates).items()))

    def answers(self, questions):
        """Questions are future sequences from the CURRENT post-evidence state."""
        answers = []
        for sequence in questions:
            values = set()
            for p, state in self.candidates:
                trace = []
                for exp in sequence:
                    obs, state = p.run(exp, state)
                    trace.append(obs)
                values.add(tuple(trace))
            answers.append({'status': 'supported' if len(values) == 1 else 'unresolved',
                            'value': next(iter(values)) if len(values) == 1 else None,
                            'alternatives': len(values)})
        return answers

    def next_experiment(self):
        self.last_selection = None
        if len(self.candidates) < 2:
            return None
        # Minimax split: program multiplicity affects ranking but not support.
        best = None
        for exp in self.pool:
            counts = Counter(p.run(exp, s)[0] for p, s in self.candidates)
            if len(counts) < 2:
                continue
            key = (max(counts.values()), cost(exp), exp.key())
            if best is None or key < best[0]:
                best = (key, exp, len(counts))
        if best is not None:
            self.last_selection = {'reason': 'immediate_minimax_split', 'outcome_groups': best[2]}
            return best[1]
        # If no immediate split exists, retain R4/R5's setup-action capability.
        # Pair BFS is an exact finite-pool witness search, not the original DPES score.
        # Behavioral equivalence under the same intervention pool is transitive.
        # Comparing every candidate to the first proves the same all-equivalent
        # result in n-1 comparisons, instead of n*(n-1)/2. The old search already
        # visited these first-anchor pairs before any other pair, so the first
        # non-equivalence witness and experiment choice remain unchanged.
        anchor = self.candidates[0]
        for right in self.candidates[1:]:
            left = anchor
            witness = distinguishing_sequence(left, right, self.pool)
            if witness is not None:
                self.last_selection = {'reason': 'future_distinguishing_setup',
                                       'outcome_groups': 1,
                                       'witness': [e.to_dict() for e in witness]}
                return witness[0]
        self.last_selection = {'reason': 'equivalent_under_permitted_interventions'}
        return None

    def explanation(self):
        families = list(self.family_counts())
        return {'status': 'representation_limit' if not families else
                'supported_within_supplied_grammar' if len(families) == 1 else 'ambiguous',
                'families': families,
                'candidate_count': len(self.candidates)}
