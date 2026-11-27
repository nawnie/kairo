import json,sys
import kairo_r44.client as base
from kairo_r11.learn import BudgetExceeded,Learner,order

def pair_run(self):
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
            # One pair-directed signature: use the shortest context that can
            # distinguish the state immediately before the divergent output.
            start=max(0,i-1); prefix=tuple(cex[:start]); suffix=tuple(cex[start:])
            self.prefixes.add(prefix); self.prefixes.add(tuple(cex[:start+1]))
            if suffix not in self.suffixes:
                self.suffixes.add(suffix); kind='added'
            else:
                kind='already_present'
            self.events.append({'type':'pair_signature_refinement','prefix':prefix,'suffix':suffix,'result':kind,'first_mismatch_index':i})
    except BudgetExceeded: status='query_or_symbol_budget_exhausted'
    return {'status':status,'model':model.to_dict() if model else None,'queries':self.queries,'input_symbols':self.symbols,'cache_hits':self.cache_hits,'observed_prefixes':len(self.cache),'rounds':rounds,'events':self.events,'access_words':order(self.prefixes),'distinguishing_suffixes':order(self.suffixes),'scope':'deterministic resettable symbolic environment; bounded conformance only','worklist_strategy':'one minimal successor-pair signature'}

Learner.run=pair_run; run=base.run
if __name__=='__main__':
    boot=json.loads(sys.stdin.readline())
    def call(req): print(json.dumps(req),flush=True); return json.loads(sys.stdin.readline())
    print(json.dumps({'op':'result','result':run(boot,call)}),flush=True)
