import json,sys,itertools
from collections import defaultdict
import kairo_r44.client as base
from kairo_r11.learn import BudgetExceeded,Learner,order
from kairo_r11.model import Model

class BoundedPartitionLearner(base.FeedbackLearner):
    def _direct(self,p):
        return tuple(self.ask(tuple(p)+(a,))[-1] for a in self.alphabet)
    def stabilize(self):
        reps=[]; direct={}; direct_classes={}; queue=list(order(self.prefixes))
        while queue:
            p=tuple(queue.pop(0)); sig=self._direct(p); direct[p]=sig
            if sig not in direct_classes:
                direct_classes[sig]=len(direct_classes); reps.append(p)
                # Expand only this representative, never every equivalent path.
                for a in self.alphabet:
                    child=p+(a,); child_sig=self._direct(child)
                    direct.setdefault(child,child_sig)
                    if child_sig not in direct_classes and child not in self.prefixes:
                        self.prefixes.add(child); queue.append(child)
            if len(self.prefixes)>self.protocol.get('representative_cap',64): raise BudgetExceeded()
        # Refine representatives using observed successor direct classes. The
        # loop is bounded and never materializes an exponential prefix tree.
        classes={p:direct_classes[direct[p]] for p in self.prefixes if p in direct}
        for _ in range(self.protocol.get('partition_rounds',8)):
            keys={}
            next_classes={}
            for p in order(self.prefixes):
                if p not in direct: direct[p]=self._direct(p)
                child_ids=tuple(direct_classes.get(direct.get(p+(a,)), -1) for a in self.alphabet)
                key=(direct[p],child_ids)
                if key not in keys: keys[key]=len(keys)
                next_classes[p]=keys[key]
            if next_classes==classes: break
            classes=next_classes
        reps_by_class={}
        for p in order(self.prefixes): reps_by_class.setdefault(classes[p],p)
        access=[reps_by_class[k] for k in sorted(reps_by_class)]
        transitions=[]
        for p in access:
            transitions.append(tuple((classes.get(p+(a,),classes[p]),direct[p][i]) for i,a in enumerate(self.alphabet)))
        self.events.append({'type':'bounded_representative_partition','candidate_prefixes':len(self.prefixes),'classes':len(access),'representative_cap':self.protocol.get('representative_cap',64),'partition_rounds':self.protocol.get('partition_rounds',8)})
        return Model(self.alphabet,tuple(transitions)),access
    def counterexample(self,model,access,depth=None):
        depth=self.protocol['middle_depth'] if depth is None else depth; tested=set(); middles=[()]
        for size in range(1,depth+1): middles.extend(itertools.product(self.alphabet,repeat=size))
        for p in access:
            for middle in middles:
                word=tuple(p)+tuple(middle)
                if not word or word in tested: continue
                tested.add(word)
                if self.ask(word)!=model.run(word): return word,len(tested)
        return None,len(tested)

def bounded_run(self):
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
            self.events.append({'type':'bounded_counterexample','word':cex,'first_mismatch_index':i})
    except BudgetExceeded: status='query_or_symbol_budget_exhausted'
    return {'status':status,'model':model.to_dict() if model else None,'queries':self.queries,'input_symbols':self.symbols,'cache_hits':self.cache_hits,'observed_prefixes':len(self.cache),'rounds':rounds,'events':self.events,'access_words':order(self.prefixes),'distinguishing_suffixes':order(self.suffixes),'scope':'deterministic resettable symbolic environment; bounded conformance only','worklist_strategy':'bounded representatives with iterative partition signatures'}

Learner.run=bounded_run
base.FeedbackLearner=BoundedPartitionLearner
run=base.run
if __name__=='__main__':
    boot=json.loads(sys.stdin.readline())
    def call(req): print(json.dumps(req),flush=True); return json.loads(sys.stdin.readline())
    print(json.dumps({'op':'result','result':run(boot,call)}),flush=True)
