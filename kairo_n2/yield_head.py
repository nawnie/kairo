from __future__ import annotations
from kairo_r44.backprop import MLP

def features(word, alphabet):
    pairs=list(zip(word,word[1:])); unique=len(set(word)); repeats=sum(a==b for a,b in pairs)
    pair_repeats=len(pairs)-len(set(pairs)); names={}; pattern=[]
    for action in word:
        if action not in names: names[action]=len(names)
        pattern.append(names[action]/max(1,len(word)-1))
    pattern=(pattern+[0.0]*8)[:8]
    return pattern+[len(word)/16, unique/max(1,len(word)), repeats/max(1,len(pairs)), pair_repeats/max(1,len(pairs))]

class YieldHead:
    """Eight-unit classifier for observed mismatch yield, proposal-only."""
    def __init__(self, alphabet, seed=7301): self.alphabet=tuple(alphabet); self.network=None; self.labels=(0,1); self.seed=seed
    def fit(self, rows, epochs=24, learning_rate=.08):
        self.network=MLP(12,8,2,self.seed); return self.network.train([features(word,self.alphabet) for word,_ in rows],[int(label) for _,label in rows],epochs,learning_rate)
    def score(self, word): return self.network.probabilities(features(word,self.alphabet))[1]
