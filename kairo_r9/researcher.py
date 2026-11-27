"""Complete family competition; prior affects experiments, not support."""
from collections import Counter
from math import lcm

from kairo_r7.boolean import catalog,output_signature,transfer_costs
from kairo_r8.researcher import PriorResearcher
from .programs import FAMILIES,audit,validate_record


class UnionResearcher(PriorResearcher):
    def __init__(self,pool,records,library,families=FAMILIES):
        self.pool=tuple(pool)
        self.families=tuple(families)
        self.policy='equal_family_mass'
        self.records=[(exp,tuple(tuple(row) for row in obs)) for exp,obs in records]
        self.candidates,stats=audit(self.records,self.families)
        self.initial_audit=stats
        self.total_consistency_action_predictions=stats['action_predictions']
        self.prediction_action_checks=0
        self.last_selection=None
        updates,_=transfer_costs(library)
        base=catalog()
        costs={(u,o):updates[u]+base[output_signature(o)][0] for u in range(256) for o in range(16)}
        maximum=max(costs.values())
        self.boolean_weights={key:1 << (maximum-value) for key,value in costs.items()}
        self.family_trace=[self.family_counts()]

    def family_counts(self):
        counts=Counter(p.family for p,_ in self.candidates)
        return {f:counts[f] for f in self.families}

    def masses(self):
        raw=[self.boolean_weights[p.model.update,p.model.output] if p.family=='boolean' else 1
             for p,_ in self.candidates]
        totals=Counter()
        for (p,_),w in zip(self.candidates,raw):
            totals[p.family]+=w
        denominator=lcm(*totals.values()) if totals else 1
        return [w*(denominator//totals[p.family]) for (p,_),w in zip(self.candidates,raw)]

    def observe(self,exp,observation):
        obs=tuple(tuple(row) for row in observation)
        validate_record(exp,obs)
        survivors=[]
        for p,state in self.candidates:
            actual,next_state=p.run(exp,state)
            if actual==obs:
                survivors.append((p,next_state))
        self.total_consistency_action_predictions+=len(self.candidates)*len(exp.actions)
        self.records.append((exp,obs))
        self.candidates=survivors
        self.family_trace.append(self.family_counts())

    def explanation(self):
        surviving=[family for family,count in self.family_counts().items() if count]
        return {'status':'representation_limit' if not surviving else
                'one_surviving_representation_family' if len(surviving)==1 else 'multiple_families_remain',
                'family_counts':self.family_counts(),'candidate_count':len(self.candidates),
                'scope':'conditional on complete supplied union; representation identity is not unique physical cause',
                'new_representation_families_invented':False}
