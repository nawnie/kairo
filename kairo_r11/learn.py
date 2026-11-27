"""Observation-table active learning; standard method, no novelty claim."""
from collections import defaultdict
from itertools import product
import random

from .model import Model


class BudgetExceeded(Exception): pass


def order(words): return sorted(words,key=lambda w:(len(w),w))


class Learner:
    def __init__(self,alphabet,query,protocol):
        self.alphabet=tuple(sorted(alphabet))
        if not self.alphabet or len(set(self.alphabet))!=len(self.alphabet): raise ValueError('invalid alphabet')
        self.query=query
        self.protocol=protocol
        self.cache={():()}
        self.prefixes={()}
        suffix_depth=protocol.get('initial_suffix_depth',1)
        initial_suffixes={word for size in range(1,suffix_depth+1) for word in product(self.alphabet,repeat=size)}
        suffix_cap=protocol.get('initial_suffix_cap')
        self.suffixes=set(order(initial_suffixes)[:suffix_cap]) if suffix_cap else initial_suffixes
        self.queries=self.symbols=self.cache_hits=0
        self.events=[]
        self.rng=random.Random(protocol['seed'])

    def ask(self,word):
        word=tuple(word)
        if word in self.cache:
            self.cache_hits+=1
            return self.cache[word]
        if self.queries>=self.protocol['query_budget'] or self.symbols+len(word)>self.protocol['symbol_budget']:
            raise BudgetExceeded()
        response=tuple(self.query(word))
        if len(response)!=len(word) or any(type(v) is not str for v in response): raise ValueError('invalid response word')
        self.queries+=1;self.symbols+=len(word)
        for size in range(len(word)+1):
            prefix,value=word[:size],response[:size]
            if prefix in self.cache and self.cache[prefix]!=value:
                raise ValueError('observed non-determinism or unreliable reset')
            self.cache[prefix]=value
        return response

    def row(self,prefix):
        return tuple(self.ask(prefix+suffix)[len(prefix):] for suffix in order(self.suffixes))

    def stabilize(self):
        while True:
            rows={s:self.row(s) for s in order(self.prefixes)}
            known=set(rows.values())
            frontier=order({s+(a,) for s in self.prefixes for a in self.alphabet}-self.prefixes)
            unclosed=next((t for t in frontier if self.row(t) not in known),None)
            if unclosed is not None:
                self.prefixes.add(unclosed)
                self.events.append({'type':'new_distinguished_access','word':unclosed})
                continue
            groups=defaultdict(list)
            for s,row in rows.items(): groups[row].append(s)
            new_suffix=None
            for group in groups.values():
                anchor=group[0]
                for other in group[1:]:
                    for a in self.alphabet:
                        left,right=self.row(anchor+(a,)),self.row(other+(a,))
                        if left!=right:
                            e=next(e for e,l,r in zip(order(self.suffixes),left,right) if l!=r)
                            new_suffix=(a,)+e
                            break
                        if self.protocol.get('selective_suffix_depth',0)>=1:
                            for b in self.alphabet:
                                left_value=self.ask(anchor+(a,b))[-1]
                                right_value=self.ask(other+(a,b))[-1]
                                if left_value!=right_value:
                                    new_suffix=(a,b)
                                    break
                            if new_suffix: break
                    if new_suffix: break
                if new_suffix: break
            if new_suffix:
                if new_suffix in self.suffixes: raise AssertionError('consistency refinement made no progress')
                self.suffixes.add(new_suffix)
                self.events.append({'type':'new_distinguishing_suffix','word':new_suffix})
                continue
            representatives={}
            for s in order(self.prefixes): representatives.setdefault(self.row(s),s)
            access=list(representatives.values())
            row_id={row:i for i,row in enumerate(representatives)}
            transitions=[]
            for s in access:
                transitions.append(tuple((row_id[self.row(s+(a,))],self.ask(s+(a,))[-1]) for a in self.alphabet))
            return Model(self.alphabet,tuple(transitions)),access

    def counterexample(self,model,access,depth=None):
        depth=self.protocol['middle_depth'] if depth is None else depth
        middles=[()]
        for size in range(1,depth+1):
            middles.extend(product(self.alphabet,repeat=size))
        tested=set()
        def check(word):
            if word in tested: return False
            tested.add(word)
            return self.ask(word)!=model.run(word)
        for prefix in access:
            for middle in middles:
                for suffix in order(self.suffixes):
                    word=prefix+middle+suffix
                    if check(word): return word,len(tested)
        for _ in range(self.protocol['random_probes']):
            word=tuple(self.rng.choice(self.alphabet) for _ in range(self.rng.randint(1,self.protocol['random_max_length'])))
            if check(word): return word,len(tested)
        return None,len(tested)

    def run(self):
        model=None;rounds=[];status='round_budget_exhausted'
        depth=self.protocol['middle_depth']
        try:
            for round_number in range(self.protocol['round_budget']):
                model,access=self.stabilize()
                before=self.queries
                cex,probes=self.counterexample(model,access,depth)
                rounds.append({'round':round_number,'states':len(model.transitions),'conformance_words':probes,
                               'new_conformance_queries':self.queries-before,'counterexample':cex})
                if cex is None:
                    if depth<self.protocol.get('max_middle_depth',depth):
                        self.events.append({'type':'conformance_depth_growth','from':depth,'to':depth+1})
                        depth+=1
                        continue
                    status='provisional_no_counterexample_in_bounded_probes'
                    break
                self.events.append({'type':'observed_counterexample','word':cex,
                                    'predicted':model.run(cex),'observed':self.ask(cex)})
                self.prefixes.update(cex[:size] for size in range(len(cex)+1))
        except BudgetExceeded:
            status='query_or_symbol_budget_exhausted'
        return {'status':status,'model':model.to_dict() if model else None,
                'queries':self.queries,'input_symbols':self.symbols,'cache_hits':self.cache_hits,
                'observed_prefixes':len(self.cache),'rounds':rounds,'events':self.events,
                'access_words':order(self.prefixes),'distinguishing_suffixes':order(self.suffixes),
                'scope':'deterministic resettable symbolic environment; bounded conformance only'}
