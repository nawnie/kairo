import json,sys,itertools
import kairo_r44.client as base
from kairo_r11.learn import BudgetExceeded,Learner,order
from kairo_r11.model import Model

class MergeLearner(base.FeedbackLearner):
    def sig(self,p):
        return tuple(self.ask(tuple(p)+(a,))[-1] for a in self.alphabet)
    def stabilize(self):
        reps=[]; seen=set(); queue=list(order(self.prefixes)); signatures={}
        while queue:
            p=tuple(queue.pop(0)); first=self.sig(p)
            # A bounded two-step signature merges provisional prefixes before
            # any of their children are admitted to the expansion queue.
            child_sigs=tuple(self.sig(p+(a,)) for a in self.alphabet)
            key=(first,child_sigs)
            signatures[p]=key
            if key in seen: continue
            seen.add(key); reps.append(p)
            for a in self.alphabet:
                child=p+(a,)
                if child not in self.prefixes and len(self.prefixes)<self.protocol.get('representative_cap',64):
                    self.prefixes.add(child); queue.append(child)
            if len(self.prefixes)>self.protocol.get('representative_cap',64): raise BudgetExceeded()
        classes={key:i for i,key in enumerate(sorted(set(signatures.values()),key=repr))}
        access=[]
        for p in order(self.prefixes):
            if p in signatures and signatures[p] in classes and not any(signatures.get(q)==signatures[p] for q in access): access.append(p)
        # Ensure deterministic representatives even when the equality check
        # above encounters non-string tuple values.
        by_class={classes[k]:p for p,k in signatures.items()}; access=[by_class[i] for i in sorted(by_class)]
        transitions=[]
        for p in access:
            transitions.append(tuple((classes.get(signatures.get(p+(a,)),classes[signatures[p]]),signatures[p][0][i]) for i,a in enumerate(self.alphabet)))
        self.events.append({'type':'incremental_representative_merge','candidate_prefixes':len(self.prefixes),'classes':len(access),'signature_width':len(self.alphabet)*9})
        return Model(self.alphabet,tuple(transitions)),access
    def counterexample(self,model,access,depth=None):
        depth=self.protocol['middle_depth'] if depth is None else depth; tested=set(); middles=[()]
        for size in range(1,depth+1): middles.extend(itertools.product(self.alphabet,repeat=size))
        for p in access:
            for m in middles:
                w=tuple(p)+tuple(m)
                if not w or w in tested: continue
                tested.add(w)
                if self.ask(w)!=model.run(w): return w,len(tested)
        return None,len(tested)

def run_merged(self):
    model=None; rounds=[]; status='round_budget_exhausted'; depth=self.protocol['middle_depth']
    try:
        for n in range(self.protocol['round_budget']):
            model,access=self.stabilize(); before=self.queries; cex,probes=self.counterexample(model,access,depth)
            rounds.append({'round':n,'states':len(model.transitions),'conformance_words':probes,'new_conformance_queries':self.queries-before,'counterexample':cex})
            if cex is None:
                if depth<self.protocol.get('max_middle_depth',depth): depth+=1; continue
                status='provisional_no_counterexample_in_bounded_probes'; break
            observed=self.ask(cex); predicted=model.run(cex); i=next((j for j,(a,b) in enumerate(zip(predicted,observed)) if a!=b),len(cex)-1)
            for size in range(i+1): self.prefixes.add(tuple(cex[:size+1]))
            self.events.append({'type':'merged_counterexample','word':cex,'first_mismatch_index':i})
    except BudgetExceeded: status='query_or_symbol_budget_exhausted'
    return {'status':status,'model':model.to_dict() if model else None,'queries':self.queries,'input_symbols':self.symbols,'cache_hits':self.cache_hits,'observed_prefixes':len(self.cache),'rounds':rounds,'events':self.events,'access_words':order(self.prefixes),'distinguishing_suffixes':order(self.suffixes),'scope':'deterministic resettable symbolic environment; bounded conformance only','worklist_strategy':'incremental two-step representative merge'}

Learner.run=run_merged
MergeLearner.run=run_merged
base.FeedbackLearner=MergeLearner
run=base.run
if __name__=='__main__':
    boot=json.loads(sys.stdin.readline())
    def call(req): print(json.dumps(req),flush=True); return json.loads(sys.stdin.readline())
    print(json.dumps({'op':'result','result':run(boot,call)}),flush=True)
