import json,sys
import kairo_r44.client as base
from kairo_r11.learn import BudgetExceeded,Learner,order

def row_pair_run(self):
    model=None; rounds=[]; status='round_budget_exhausted'; depth=self.protocol['middle_depth']
    try:
        for n in range(self.protocol['round_budget']):
            model,access=self.stabilize(); before=self.queries; cex,probes=self.counterexample(model,access,depth)
            rounds.append({'round':n,'states':len(model.transitions),'conformance_words':probes,'new_conformance_queries':self.queries-before,'counterexample':cex})
            if cex is None:
                if depth<self.protocol.get('max_middle_depth',depth): depth+=1; continue
                status='provisional_no_counterexample_in_bounded_probes'; break
            predicted=model.run(cex); observed=self.ask(cex)
            i=next((j for j,(a,b) in enumerate(zip(predicted,observed)) if a!=b),None)
            if i is None: status='invalid_counterexample'; break
            prefix=tuple(cex[:i]); action=cex[i]
            self.prefixes.add(prefix)
            # Materialize the complete observed successor row for this prefix.
            # This is learner-visible transition evidence, not evaluator truth.
            successors=[]
            for symbol in self.alphabet:
                child=prefix+(symbol,); self.prefixes.add(child); self.ask(child)
                successors.append({'action':symbol,'prefix':child})
            self.events.append({'type':'row_pair_materialization','prefix':prefix,'divergent_action':action,'successors':successors})
    except BudgetExceeded: status='query_or_symbol_budget_exhausted'
    return {'status':status,'model':model.to_dict() if model else None,'queries':self.queries,'input_symbols':self.symbols,'cache_hits':self.cache_hits,'observed_prefixes':len(self.cache),'rounds':rounds,'events':self.events,'access_words':order(self.prefixes),'distinguishing_suffixes':order(self.suffixes),'scope':'deterministic resettable symbolic environment; bounded conformance only','worklist_strategy':'full observed one-step successor row'}

Learner.run=row_pair_run; run=base.run
if __name__=='__main__':
    boot=json.loads(sys.stdin.readline())
    def call(req): print(json.dumps(req),flush=True); return json.loads(sys.stdin.readline())
    print(json.dumps({'op':'result','result':run(boot,call)}),flush=True)
