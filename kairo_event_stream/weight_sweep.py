"""Activation-weight sweep for the frozen N2 proposal on fresh seeds."""
from __future__ import annotations
import json, math
from .experiment import ROOT

SEEDS=tuple(range(5200,5212)); CONDITIONS=('valid','missing','permuted'); STEPS=40; ARMS=4; WEIGHTS=(0.0,.25,.5,.75,1.0)
def regime(seed,t): return (seed//100+t//8+seed%3)%ARMS
def enc(a,h,la,lr,t):
    v=[0.0]*22; v[a]=1; v[4+(h if h>=0 else 4)]=1; v[9+la]=1; v[13]=lr; v[14+t%8]=1; return v
def score(state,v):
    hidden=[math.tanh(sum(w*x for w,x in zip(row,v))+b) for row,b in zip(state['w1'],state['b1'])]
    z=[sum(w*x for w,x in zip(row,hidden))+b for row,b in zip(state['w2'],state['b2'])]; m=max(z); e=[math.exp(x-m) for x in z]; return e[1]/sum(e)
def episode(seed,condition,state,weight):
    rates=[.5]*4; la=0; lr=0; history=[]; total=0
    for t in range(STEPS):
        cur=regime(seed,t)
        if condition=='permuted': cur=(2,0,3,1)[cur]
        history.append(cur); hint=history[t-2] if t>=2 else None
        if condition=='missing': hint=None
        fallback=max(range(4),key=lambda a:(rates[a],-a)); arm=fallback
        if hint is not None:
            proposes=score(state,enc(hint,hint,la,lr,t)) >= score(state,enc(fallback,hint,la,lr,t))
            activates=((seed*31+t*17)%100) < 100*weight
            if proposes and activates: arm=hint
        y=int(arm==cur); total+=y; rates[arm]=.9*rates[arm]+.1*y; la=arm; lr=y
    return total
def main():
    primary=json.loads((ROOT/'verification'/'EVENT_STREAM_AUDIT.json').read_text()); state=primary['network_state']; result={}
    for condition in CONDITIONS:
        result[condition]={str(w):{'reward':sum(episode(seed,condition,state,w) for seed in SEEDS),'steps':len(SEEDS)*STEPS} for w in WEIGHTS}
    out=ROOT/'verification'/'EVENT_STREAM_N2_WEIGHT_SWEEP.json'; out.write_text(json.dumps({'fresh_seeds':SEEDS,'conditions':CONDITIONS,'weights':WEIGHTS,'retrained':False,'result':result},indent=2)+'\n'); print(json.dumps(result,indent=2,sort_keys=True))
if __name__=='__main__': main()
