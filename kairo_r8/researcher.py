"""An experience-derived prior chooses actions, never removes possible worlds."""
from collections import defaultdict

from kairo_r6a.programs import cost
from kairo_r6a.researcher import distinguishing_sequence
from kairo_r7.boolean import catalog, output_signature, transfer_costs
from kairo_r7.researcher import ConstraintResearcher


class CountedProgram:
    def __init__(self,program,owner):
        self.program,self.owner = program,owner

    def run(self,exp,state):
        self.owner.prediction_action_checks += len(exp.actions)
        return self.program.run(exp,state)


class PriorResearcher(ConstraintResearcher):
    def __init__(self,pool,records,library,policy='mixture'):
        if policy not in ('uniform','learned','mixture'):
            raise ValueError('unknown policy')
        super().__init__(pool,records)
        self.policy = policy
        update_costs,_ = transfer_costs(library)
        base = catalog()
        output_costs = {o:base[output_signature(o)][0] for o in range(16)}
        costs = {(u,o):update_costs[u]+output_costs[o] for u in range(256) for o in range(16)}
        maximum = max(costs.values())
        self.weights = {key:1 << (maximum-value) for key,value in costs.items()}
        self.prediction_action_checks = 0

    def masses(self):
        n = len(self.candidates)
        raw = [self.weights[p.update,p.output] for p,_ in self.candidates]
        total = sum(raw)
        if self.policy == 'uniform':
            return [1]*n
        if self.policy == 'learned':
            return raw
        # Equal mixture of the normalized uniform and learned posteriors.
        # Multiplying by 2*n*total gives these exact integer masses.
        return [total+n*w for w in raw]

    def next_experiment(self):
        self.last_selection = None
        if len(self.candidates) < 2:
            return None
        masses = self.masses()
        best = None
        for exp in self.pool:
            groups = defaultdict(lambda:[0,0])
            for (program,state),mass in zip(self.candidates,masses):
                obs,_ = program.run(exp,state)
                self.prediction_action_checks += len(exp.actions)
                groups[obs][0] += 1
                groups[obs][1] += mass
            if len(groups) < 2:
                continue
            numerator = sum(count*mass for count,mass in groups.values())
            key = (numerator,cost(exp),exp.key())
            if best is None or key < best[0]:
                best = key,exp,len(groups)
        if best:
            self.last_selection = {'reason':'prior_expected_survivors','policy':self.policy,
                                   'expected_remaining_numerator':best[0][0],
                                   'expected_remaining_denominator':sum(masses),
                                   'outcome_groups':best[2]}
            return best[1]
        anchor = (CountedProgram(self.candidates[0][0],self),self.candidates[0][1])
        for program,state in self.candidates[1:]:
            witness = distinguishing_sequence(anchor,(CountedProgram(program,self),state),self.pool)
            if witness:
                self.last_selection = {'reason':'future_distinguishing_setup',
                                       'witness':[e.to_dict() for e in witness]}
                return witness[0]
        self.last_selection = {'reason':'equivalent_under_permitted_interventions'}
        return None
