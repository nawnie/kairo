"""Challenge selection using distinctions predicted by the learned hypothesis."""
from itertools import combinations,product
from kairo_r11.learn import order
from .transfer import TransferLearner


def residual(model,state,word):
    output=[]
    for a in word:
        state,value=model.transitions[state][model.alphabet.index(a)];output.append(value)
    return tuple(output)


def compact_suffixes(model,suffixes):
    uncovered=set(combinations(range(len(model.transitions)),2));selected=[]
    coverage={word:{(a,b) for a,b in uncovered if residual(model,a,word)!=residual(model,b,word)}
              for word in order(suffixes)}
    while uncovered:
        best=min(coverage,key=lambda w:(-len(coverage[w]&uncovered),len(w),w))
        if not coverage[best]&uncovered:raise ValueError('suffixes do not distinguish the inferred states')
        selected.append(best);uncovered-=coverage[best]
    return order(set(selected)|{()})


class CompactLearner(TransferLearner):
    def counterexample(self,model,access,depth=None):
        depth=self.protocol['middle_depth'] if depth is None else depth
        suffixes=compact_suffixes(model,self.suffixes)
        self.events.append({'type':'compact_challenge_suffixes','full_count':len(self.suffixes),
            'selected_count':len(suffixes),'selected':suffixes,'states':len(model.transitions)})
        middles=[()]
        for size in range(1,depth+1):middles.extend(product(self.alphabet,repeat=size))
        tested=set()
        def check(word):
            if word in tested:return False
            tested.add(word)
            return self.ask(word)!=model.run(word)
        for prefix in access:
            for middle in middles:
                for suffix in suffixes:
                    word=prefix+middle+suffix
                    if check(word):return word,len(tested)
        for _ in range(self.protocol['random_probes']):
            word=tuple(self.rng.choice(self.alphabet) for _ in range(self.rng.randint(1,self.protocol['random_max_length'])))
            if check(word):return word,len(tested)
        return None,len(tested)
