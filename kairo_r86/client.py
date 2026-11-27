import json,sys
from collections import defaultdict
import kairo_r44.client as base
from kairo_r11.learn import BudgetExceeded,Learner,order
from kairo_r11.model import Model

class PartitionLearner(base.FeedbackLearner):
    def _direct(self,prefix):
        return tuple(self.ask(tuple(prefix)+(a,))[-1] for a in self.alphabet)

    def stabilize(self):
        # Worklist closure: only observed prefixes and one-step successors are
        # retained; state identities are compact signatures, not full rows.
        pending=list(order(self.prefixes)); seen=set(self.prefixes)
        while pending:
            prefix=pending.pop(0)
            self._direct(prefix)
            for action in self.alphabet:
                child=tuple(prefix)+(action,)
                if child not in seen:
                    seen.add(child); self.prefixes.add(child); pending.append(child)
                if len(seen)>self.protocol.get('state_cap',256)*8:
                    raise BudgetExceeded()
        signatures={p:self._direct(p) for p in order(self.prefixes)}
        classes={}; changed=True
        while changed:
            changed=False; next_classes={}
            for p in order(self.prefixes):
                transition_ids=tuple(classes.get(tuple(p)+(a,), -1) for a in self.alphabet)
                key=(signatures[p],transition_ids)
                if key not in next_classes: next_classes[key]=len(next_classes)
                if classes.get(p)!=next_classes[key]: changed=True
            classes=next_classes
        reps={};
        for p in order(self.prefixes): reps.setdefault(classes[p],p)
        access=[reps[i] for i in sorted(reps)]
        transitions=[]
        for p in access:
            transitions.append(tuple((classes[tuple(p)+(a,)], signatures[p][i]) for i,a in enumerate(self.alphabet)))
        self.events.append({'type':'compact_partition_refinement','candidate_prefixes':len(self.prefixes),'classes':len(access),'signature_width':len(self.alphabet),'query_attribution':'direct_output_and_successor_signature'})
        return Model(self.alphabet,tuple(transitions)),access

    def counterexample(self,model,access,depth=None):
        depth=self.protocol['middle_depth'] if depth is None else depth
        middles=[()]
        import itertools
        for size in range(1,depth+1): middles.extend(itertools.product(self.alphabet,repeat=size))
        tested=set()
        for prefix in access:
            for middle in middles:
                word=tuple(prefix)+tuple(middle)
                if not word or word in tested: continue
                tested.add(word)
                if self.ask(word)!=model.run(word): return word,len(tested)
        return None,len(tested)

base.FeedbackLearner=PartitionLearner
run=base.run
if __name__=='__main__':
    boot=json.loads(sys.stdin.readline())
    def call(req): print(json.dumps(req),flush=True); return json.loads(sys.stdin.readline())
    print(json.dumps({'op':'result','result':run(boot,call)}),flush=True)
