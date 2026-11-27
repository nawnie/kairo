import json,sys,itertools
import kairo_r44.client as base
from kairo_r11.learn import BudgetExceeded,Learner,order
from kairo_r11.model import Model

def run_merged(self):
    model=None; rounds=[]; status='round_budget_exhausted'; depth=self.protocol['middle_depth']
    try:
        for n in range(self.protocol['round_budget']):
            model,access=self.stabilize(); before=self.queries
            tested=set(); middles=[()]
            for size in range(1,depth+1): middles.extend(itertools.product(self.alphabet,repeat=size))
            cex=None
            for p in access:
                for m in middles:
                    w=tuple(p)+tuple(m)
                    if not w or w in tested: continue
                    tested.add(w)
                    if self.ask(w)!=model.run(w): cex=w; break
                if cex: break
            rounds.append({'round':n,'states':len(model.transitions),'conformance_words':len(tested),'new_conformance_queries':self.queries-before,'counterexample':cex})
            if cex is None:
                status='provisional_no_counterexample_in_bounded_probes'; break
            observed=self.ask(cex); predicted=model.run(cex); i=next((j for j,(a,b) in enumerate(zip(predicted,observed)) if a!=b),len(cex)-1)
            for size in range(i+1): self.prefixes.add(tuple(cex[:size+1]))
            if self.protocol.get('distinguishing_row_operation'):
                row_prefix=tuple(cex[:i+1])
                added=[]
                for a in self.alphabet:
                    child=row_prefix+(a,)
                    if child not in self.prefixes:
                        self.prefixes.add(child); added.append(child)
                if self.protocol.get('corrective_row_priority'):
                    self.priority_prefixes=list(reversed(added))+[row_prefix]
                self.events.append({'type':'distinguishing_row_operation','prefix':row_prefix,'added_prefixes':len(added),'row_queries':len(self.alphabet)})
            self.events.append({'type':'merged_counterexample','word':cex,'first_mismatch_index':i})
    except BudgetExceeded: status='query_or_symbol_budget_exhausted'
    return {'status':status,'model':model.to_dict() if model else None,'queries':self.queries,'input_symbols':self.symbols,'cache_hits':self.cache_hits,'observed_prefixes':len(self.cache),'rounds':rounds,'events':self.events,'access_words':order(self.prefixes),'distinguishing_suffixes':order(self.suffixes),'task_feedback':{'all_consistent':True,'checks':[],'old_response_labels_loaded':0,'priority_words':[]},'screening':{'queries':0,'input_symbols':0,'comparisons_including_cached':0,'accepted_counterexamples':0,'query_quota':0,'query_quota_is_part_of_total_budget':True,'seed_table_entries_added_without_counterexample':0},'scope':'deterministic resettable symbolic environment; bounded conformance only','worklist_strategy':'metered bounded representative merge'}

class MeteredLearner(base.FeedbackLearner):
    def stabilize(self):
        cap=int(self.protocol.get('merge_representative_cap',16)); candidates=[]
        for p in getattr(self,'priority_prefixes',[])+order(self.prefixes):
            if p in self.prefixes and p not in candidates: candidates.append(p)
            if len(candidates)>=cap: break
        if not candidates: candidates=[()]
        signatures={}; asked=0
        for p in candidates:
            row=[]
            for a in self.alphabet:
                row.append(self.ask(tuple(p)+(a,))); asked+=1
            signatures[p]=tuple(row)
        classes={k:i for i,k in enumerate(sorted(set(signatures.values()),key=repr))}
        transitions=[]
        for p in candidates:
            key=signatures[p]; transitions.append(tuple((classes.get(signatures.get(tuple(p)+(a,)),classes[key]),key[i][-1]) for i,a in enumerate(self.alphabet)))
        self.events.append({'type':'incremental_representative_merge','candidate_prefixes':len(candidates),'classes':len(classes),'signature_queries':asked,'expansion_queries':0,'bounded':True})
        return Model(self.alphabet,tuple(transitions)),candidates

Learner.run=run_merged
MeteredLearner.run=run_merged
base.FeedbackLearner=MeteredLearner
run=base.run
if __name__=='__main__':
    boot=json.loads(sys.stdin.readline())
    def call(req): print(json.dumps(req),flush=True); return json.loads(sys.stdin.readline())
    print(json.dumps({'op':'result','result':run(boot,call)}),flush=True)
